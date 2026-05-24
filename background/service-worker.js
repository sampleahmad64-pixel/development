// ================================================
// NEXUS TRADING TERMINAL - LEAN BACKGROUND SERVICE WORKER
// Pure Execution Reconnector - Communicates with Python Core
// ================================================

const BACKEND_URL = "http://localhost:8000";
const MEXC_URL_PATTERN = /^https:\/\/(www\.)?mexc\.com/;

class ResilientBackgroundService {
    constructor() {
        this.state = {
            mexcTabId: null,
            connected: false,
            heartbeatIntervalId: null,
            lastHeartbeatSuccess: false,
            executedNonces: new Set()
        };

        this.reconnectDelayMs = 1000;
        this.maxReconnectDelayMs = 60000;
        
        this.init();
    }

    async init() {
        console.log("[Nexus SW] Rebuilding Execution Service Worker...");
        this.setupMessageListener();
        this.startSSELoop();
        this.startHeartbeatLoop();
    }

    setupMessageListener() {
        chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
            if (message.action === "getStatus") {
                sendResponse({
                    success: true,
                    connected: this.state.connected,
                    lastHeartbeat: this.state.lastHeartbeatSuccess,
                    mexcTabId: this.state.mexcTabId
                });
            }
            return true;
        });
    }

    async startSSELoop() {
        while (true) {
            try {
                console.log(`[Nexus SW] Connecting to Python SSE stream at ${BACKEND_URL}/api/commands ...`);
                const response = await fetch(`${BACKEND_URL}/api/commands`);
                
                if (!response.ok) {
                    throw new Error(`HTTP Error ${response.status}`);
                }

                this.state.connected = true;
                this.reconnectDelayMs = 1000; // Reset backoff
                
                const reader = response.body.getReader();
                const decoder = new TextDecoder();
                let buffer = "";

                while (true) {
                    const { value, done } = await reader.read();
                    if (done) break;

                    buffer += decoder.decode(value, { stream: true });
                    const parts = buffer.split("\n\n");
                    buffer = parts.pop() || ""; // Save trailing incomplete chunk

                    for (const part of parts) {
                        const trimmed = part.trim();
                        if (!trimmed) continue;

                        // Parse SSE command event
                        if (trimmed.includes("event: command")) {
                            const lines = trimmed.split("\n");
                            const dataLine = lines.find(l => l.startsWith("data: "));
                            if (dataLine) {
                                try {
                                    const command = JSON.parse(dataLine.substring(6));
                                    await this.handleExecutionCommand(command);
                                } catch (parseErr) {
                                    console.error("[Nexus SW] Failed to parse command data:", parseErr);
                                }
                            }
                        }
                    }
                }
            } catch (err) {
                this.state.connected = false;
                console.warn(`[Nexus SW] SSE connection lost: ${err.message}. Retrying in ${this.reconnectDelayMs}ms...`);
                await new Promise(r => setTimeout(r, this.reconnectDelayMs));
                this.reconnectDelayMs = Math.min(this.reconnectDelayMs * 2, this.maxReconnectDelayMs);
            }
        }
    }

    async startHeartbeatLoop() {
        console.log("[Nexus SW] Initiating 5-second DOM Reality Heartbeat...");
        while (true) {
            await new Promise(r => setTimeout(r, 5000));
            try {
                const tabId = await this.getExecutionTabId();
                if (!tabId) {
                    await this.relayHeartbeat(false, null);
                    continue;
                }

                // Query positions list directly from MEXC page DOM
                try {
                    const posInfo = await chrome.tabs.sendMessage(tabId, { action: "getPositionInfo" });
                    if (posInfo && posInfo.success) {
                        await this.relayHeartbeat(posInfo.hasPosition, posInfo.positionInfo || null);
                        this.state.lastHeartbeatSuccess = true;
                    } else {
                        await this.relayHeartbeat(false, null);
                        this.state.lastHeartbeatSuccess = false;
                    }
                } catch (tabErr) {
                    console.warn("[Nexus SW] Heartbeat tab message query rejected:", tabErr.message);
                    await this.relayHeartbeat(false, null);
                    this.state.lastHeartbeatSuccess = false;
                }
            } catch (err) {
                console.error("[Nexus SW] Heartbeat execution failed:", err);
            }
        }
    }

    async relayHeartbeat(hasPosition, positionDetails) {
        try {
            let tabUrl = "https://www.mexc.com";
            const tabId = await this.getExecutionTabId();
            if (tabId) {
                try {
                    const tab = await chrome.tabs.get(tabId);
                    if (tab && tab.url) {
                        tabUrl = tab.url;
                    }
                } catch (e) {
                    // Ignore tab query errors
                }
            }

            await fetch(`${BACKEND_URL}/api/heartbeat`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    timestamp: Date.now() / 1000,
                    url: tabUrl,
                    hasPosition: hasPosition,
                    positionDetails: positionDetails
                })
            });
        } catch (e) {
            // Backend offline - silent fail
        }
    }

    async handleExecutionCommand(cmd) {
        console.log(`[Nexus SW] Intercepted execution command from Python Core:`, cmd);
        
        // 1. Transaction Expiry / Stale Check (Max 10 seconds age)
        const cmdTime = cmd.timestamp || Date.now();
        const ageMs = Date.now() - cmdTime;
        if (ageMs > 10000) {
            console.warn(`[Nexus SW] Discarding stale command ${cmd.commandId} (Age: ${ageMs}ms).`);
            await this.relayExecutionResult(cmd.commandId, false, cmd.action, `Command discarded as stale (Age: ${ageMs}ms)`);
            return;
        }

        // 2. Transaction Nonce validation
        if (this.state.executedNonces.has(cmd.commandId)) {
            console.warn(`[Nexus SW] Duplicate command nonce detected: ${cmd.commandId}. Discarding.`);
            return;
        }

        // Add to cache
        this.state.executedNonces.add(cmd.commandId);
        if (this.state.executedNonces.size > 100) {
            const firstVal = this.state.executedNonces.values().next().value;
            if (firstVal !== undefined) this.state.executedNonces.delete(firstVal);
        }

        // 2. Query target execution tab
        const tabId = await this.getExecutionTabId();
        if (!tabId) {
            console.error("[Nexus SW] Execution blocked - No active MEXC tab available!");
            await this.relayExecutionResult(cmd.commandId, false, cmd.action, "No active tab");
            return;
        }

        // 3. Delegate execution directly to mexc-executor content script
        try {
            console.log(`[Nexus SW] Forwarding action '${cmd.action}' to content script tab ${tabId}...`);
            const response = await chrome.tabs.sendMessage(tabId, cmd);
            
            if (response && response.success) {
                console.log(`[Nexus SW] Content Script reported successful execution:`, response);
                
                // Construct result callback
                const filledPrice = response.positionInfo?.entryPrice || cmd.triggerPrice || null;
                const filledSize = response.positionInfo?.size || cmd.amount || null;
                
                await this.relayExecutionResult(
                    cmd.commandId, 
                    true, 
                    cmd.action, 
                    null, 
                    filledPrice, 
                    filledSize,
                    response.pnl || null,
                    response.exitStatus || null,
                    response.positionInfo || null
                );
            } else {
                const errMsg = response?.error || "Execution failed in DOM";
                console.error(`[Nexus SW] Content script failed DOM execution: ${errMsg}`);
                await this.relayExecutionResult(cmd.commandId, false, cmd.action, errMsg);
            }
        } catch (err) {
            console.error("[Nexus SW] Message delegation error:", err);
            await this.relayExecutionResult(cmd.commandId, false, cmd.action, err.message);
        }
    }

    async relayExecutionResult(cmdId, success, action, errorMsg = null, price = null, size = null, pnl = null, status = null, details = null) {
        try {
            const payload = {
                commandId: cmdId,
                success: success,
                actionExecuted: action,
                verifiedInDOM: success,
                filledPrice: price,
                filledSize: size,
                pnl: pnl,
                exitStatus: status,
                positionDetails: details
            };
            
            await fetch(`${BACKEND_URL}/api/execution-result`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });
            console.log(`[Nexus SW] Successfully posted execution result callback for ${cmdId}`);
        } catch (e) {
            console.error("[Nexus SW] Failed to post execution result callback:", e);
        }
    }

    async getExecutionTabId() {
        if (this.state.mexcTabId) {
            try {
                const tab = await chrome.tabs.get(this.state.mexcTabId);
                if (tab && MEXC_URL_PATTERN.test(tab.url || "")) {
                    return this.state.mexcTabId;
                }
                this.state.mexcTabId = null;
            } catch {
                this.state.mexcTabId = null;
            }
        }

        const mexcTabs = await chrome.tabs.query({ url: "https://www.mexc.com/*" });
        if (mexcTabs.length > 0) {
            this.state.mexcTabId = mexcTabs[0].id;
            await this._ensureContentScript(mexcTabs[0].id);
            return mexcTabs[0].id;
        }

        return null;
    }

    async _ensureContentScript(tabId) {
        try {
            const pingResp = await chrome.tabs.sendMessage(tabId, { action: "ping" });
            if (pingResp && pingResp.success) return; 
        } catch {
            // not loaded - ignore
        }

        try {
            await chrome.scripting.executeScript({
                target: { tabId },
                files: ["content/mexc-executor.js"]
            });
            console.log(`[Nexus SW] Successfully injected execution content script into tab ${tabId}`);
            await new Promise(r => setTimeout(r, 300));
        } catch (error) {
            console.error(`[Nexus SW] Content script injection failed for tab ${tabId}:`, error);
        }
    }
}

// Instantiate Execution Background Service
new ResilientBackgroundService();
