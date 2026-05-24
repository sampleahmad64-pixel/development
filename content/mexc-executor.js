// ================================================
// NEXUS TRADING TERMINAL - MEXC EXECUTOR
// Content script for MEXC order execution
// With execution safety features and selector fallbacks
// ================================================

/**
 * MEXC Executor - DOM automation for order execution
 * Enhanced with duplicate prevention, verification, and selector fallbacks
 */
class MEXCExecutor {
    constructor() {
        this.isReady = false;
        this.selectorVersion = '1.0.1';  // Track selector version for debugging

        // Default config with FALLBACK CHAINS for resilience
        // Each selector can be a string or array of strings (tried in order)
        this.config = {
            selectors: {
                orderInput: [
                    "//input[contains(@placeholder, 'Please enter quantity')]",
                    "//input[contains(@placeholder, 'Quantity')]",
                    "//input[contains(@class, 'order-input')]"
                ],
                longBtn: [
                    "//div[@data-testid='contract-trade-quick-open-long-btn']",
                    "//button[contains(., 'Open Long')]",
                    "//button[contains(@class, 'long-btn')]"
                ],
                shortBtn: [
                    "//div[@data-testid='contract-trade-quick-open-short-btn']",
                    "//button[contains(., 'Open Short')]",
                    "//button[contains(@class, 'short-btn')]"
                ],
                flashClose: [
                    "(//span[normalize-space()='Flash Close'])[1]",
                    "//button[contains(., 'Flash Close')]"
                ],
                modalClose: [
                    "//span[@class='ant-modal-close-x']//*[name()='svg']",
                    "//span[@class='ant-modal-close-x']",
                    "//button[@aria-label='Close']"
                ],
                modalCloseSpan: "//span[@class='ant-modal-close-x']",
                openOrdersTab: [
                    "//div[@role='tab'][span[starts-with(normalize-space(), 'Open Order')]]",
                    "//div[contains(@class, 'tab')][contains(., 'Open Order')]"
                ],
                openOrders1: "//span[normalize-space()='Open Orders(1)']",
                openOrders2: "//span[normalize-space()='Open Orders(2)']",
                cancelAll: [
                    "//a[normalize-space()='Cancel All']",
                    "//button[normalize-space()='Cancel All']"
                ],
                confirmBtn: [
                    "//button[@type='button' and span[normalize-space()='Confirm']]",
                    "//button[contains(@class, 'confirm')]",
                    "//button[normalize-space()='Confirm']"
                ],
                confirmBtnPrimary: "//button[@class='ant-btn ant-btn-primary']//span[contains(text(),'Confirm')]",
                positionsTab: [
                    "//div[@role='tab'][span[starts-with(normalize-space(), 'Open Position')]]",
                    "//div[contains(@class, 'tab')][contains(., 'Position')]"
                ],
                positions1: "//span[normalize-space()='Positions(1)']",
                positions2: "//span[normalize-space()='Positions(2)']",
                tpslTrailAmountInput: "(//input[@type='text'])[5]",
                tpslAmountInput: "(//input[@type='text'])[6]",
                closeLongBtn: [
                    "//button[@data-testid='contract-trade-close-long-btn']",
                    "//button[contains(., 'Close Long')]"
                ],
                closeShortBtn: [
                    "//button[@data-testid='contract-trade-close-short-btn']",
                    "//button[contains(., 'Close Short')]"
                ],
                positionCount: "//span[contains(text(), 'Positions(')]",
                positionRow: "//div[contains(@class, 'position-row')] | //tr[contains(@class, 'position')]"
            }
        };

        this.setupMessageListener();
        this.loadConfig();

        // Execution safety state
        this.pendingExecution = false;       // Prevent duplicate executions
        this.lastExecutionTime = null;       // Track last execution
        this.lastExecutedDirection = null;   // Track last direction (long/short)
        this.executionLog = [];              // Execution history log
        this.minExecutionIntervalMs = 2000;  // Minimum 2s between executions

        // Selector validation cache
        this.validatedSelectors = {};
    }

    /**
     * Validate an XPath selector
     * @param {string} xpath - XPath to validate
     * @returns {boolean} - Whether the XPath is valid syntax
     */
    validateXPath(xpath) {
        try {
            document.evaluate(xpath, document, null, XPathResult.ANY_TYPE, null);
            return true;
        } catch (e) {
            console.warn('[Nexus] Invalid XPath:', xpath, e.message);
            return false;
        }
    }

    /**
     * Resolve a selector (handle fallback arrays)
     * Returns the first working selector or null
     * @param {string|Array} selector - Selector or array of fallback selectors
     * @returns {Element|null} - Found element
     */
    resolveSelector(selector) {
        const selectors = Array.isArray(selector) ? selector : [selector];

        for (const xpath of selectors) {
            try {
                const element = document.evaluate(
                    xpath,
                    document,
                    null,
                    XPathResult.FIRST_ORDERED_NODE_TYPE,
                    null
                ).singleNodeValue;

                if (element) {
                    return { element, usedSelector: xpath };
                }
            } catch (e) {
                // Continue to next fallback
            }
        }

        return null;
    }

    /**
     * Get the best working selector from a fallback chain
     * @param {string} key - Selector key
     * @returns {string|null} - Working selector or null
     */
    getWorkingSelector(key) {
        const selector = this.config.selectors[key];
        if (!selector) return null;

        const result = this.resolveSelector(selector);
        return result ? result.usedSelector : null;
    }

    /**
     * Verify all critical selectors are working
     * @returns {object} - Verification results
     */
    verifyCriticalSelectors() {
        const critical = ['orderInput', 'longBtn', 'shortBtn', 'positionsTab'];
        const results = {};

        for (const key of critical) {
            const working = this.getWorkingSelector(key);
            results[key] = {
                found: !!working,
                selector: working
            };
        }

        const allFound = Object.values(results).every(r => r.found);
        return { success: allFound, details: results, version: this.selectorVersion };
    }

    /**
     * Load configuration from storage
     * BUG-04 FIX: Smart merge that preserves array fallback chains
     */
    async loadConfig() {
        if (typeof chrome === 'undefined' || !chrome.storage || !chrome.storage.local) {
            console.log('[Nexus] chrome.storage.local not available in this context, skipping config load');
            return;
        }
        try {
            const result = await chrome.storage.local.get('xpathConfig');
            if (result.xpathConfig) {
                this._mergeSelectors(result.xpathConfig);
                console.log('[Nexus] Loaded XPath configuration (smart merge)', this.config.selectors);
            }
        } catch (error) {
            console.error('[Nexus] Failed to load XPath config:', error);
        }
    }

    /**
     * Smart merge selectors: preserves fallback chain arrays
     * - If stored value is an array: replaces the existing array entirely
     * - If stored value is a string and existing is an array: prepend as first choice
     * - If stored value is a string and existing is a string: replace directly
     * @param {object} storedConfig - XPath config from storage
     */
    _mergeSelectors(storedConfig) {
        for (const [key, storedValue] of Object.entries(storedConfig)) {
            const existingValue = this.config.selectors[key];

            if (Array.isArray(storedValue)) {
                // Stored is already an array — use as-is (user knows what they want)
                this.config.selectors[key] = storedValue;
            } else if (typeof storedValue === 'string' && Array.isArray(existingValue)) {
                // Stored is a string but built-in is array — prepend to chain (don't clobber)
                if (!existingValue.includes(storedValue)) {
                    this.config.selectors[key] = [storedValue, ...existingValue];
                }
                // If already in chain, keep existing order
            } else {
                // Both strings — simple override
                this.config.selectors[key] = storedValue;
            }
        }
    }

    /**
     * Set up message listener for commands from background script
     */
    setupMessageListener() {
        chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
            this.handleMessage(message, sender, sendResponse);
            return true; // Keep channel open for async response
        });

        console.log('[Nexus] MEXC Executor initialized with safety features');
    }

    /**
     * Handle incoming messages with safety checks
     */
    async handleMessage(message, sender, sendResponse) {
        try {
            switch (message.action) {
                case 'updateXPathConfig':
                    this._mergeSelectors(message.config);
                    console.log('[Nexus] Updated XPath configuration (smart merge)', this.config.selectors);
                    sendResponse({ success: true });
                    break;

                case 'testConnection':
                    const testResult = await this.testConnection();
                    sendResponse({ success: testResult.success, message: testResult.message });
                    break;

                case 'executeLong':
                    const longResult = await this.safeExecuteLong(message.amount, message.trailAmount, message.signalId);
                    sendResponse(longResult);
                    break;

                case 'executeShort':
                    const shortResult = await this.safeExecuteShort(message.amount, message.trailAmount, message.signalId);
                    sendResponse(shortResult);
                    break;

                case 'closePosition':
                    const closeResult = await this.safeClosePosition(message.signalId);
                    sendResponse(closeResult);
                    break;

                case 'ping':
                    sendResponse({ success: true, ready: this.isReady, pending: this.pendingExecution });
                    break;

                case 'getExecutionLog':
                    sendResponse({ success: true, log: this.executionLog.slice(-20) }); // Last 20 entries
                    break;

                case 'getPositionInfo':
                    const posInfo = await this.getPositionInfo(false);
                    sendResponse(posInfo);
                    break;

                case 'executeQuickLong':
                    const qLongResult = await this.safeExecuteQuickLong(message.amount);
                    sendResponse(qLongResult);
                    break;

                case 'executeQuickShort':
                    const qShortResult = await this.safeExecuteQuickShort(message.amount);
                    sendResponse(qShortResult);
                    break;

                default:
                    sendResponse({ success: false, error: 'Unknown action' });
            }
        } catch (error) {
            console.error('[Nexus] Executor error:', error);
            this.logExecution('error', null, { error: error.message });
            sendResponse({ success: false, error: error.message });
        }
    }

    /**
     * Log execution attempt
     */
    logExecution(action, signalId, details = {}) {
        const entry = {
            timestamp: Date.now(),
            action,
            signalId,
            ...details
        };
        this.executionLog.push(entry);

        // Keep only last 100 entries
        if (this.executionLog.length > 100) {
            this.executionLog = this.executionLog.slice(-100);
        }

        console.log('[Nexus] Execution log:', entry);
    }

    /**
     * Safe execution wrapper for Long orders
     */
    async safeExecuteLong(amount, trailAmount, signalId) {
        // Check for duplicate execution
        if (this.pendingExecution) {
            return { success: false, error: 'Execution already in progress', blocked: true };
        }

        // Check minimum interval
        if (this.lastExecutionTime && (Date.now() - this.lastExecutionTime) < this.minExecutionIntervalMs) {
            return { success: false, error: 'Too soon after last execution', blocked: true };
        }

        try {
            this.pendingExecution = true;
            this.logExecution('long_start', signalId, { amount, trailAmount });

            await this.executeLongOrder(amount, trailAmount);

            // Verify position was opened
            await this.wait(1000);
            const posInfo = await this.getPositionInfo(true);

            this.lastExecutionTime = Date.now();
            this.lastExecutedDirection = 'long';
            this.pendingExecution = false;

            this.logExecution('long_complete', signalId, { amount, verified: posInfo.hasPosition });

            return {
                success: true,
                action: 'long',
                verified: posInfo.hasPosition,
                positionInfo: posInfo
            };
        } catch (error) {
            this.pendingExecution = false;
            this.logExecution('long_error', signalId, { error: error.message });
            throw error;
        }
    }

    /**
     * Safe execution wrapper for Short orders
     */
    async safeExecuteShort(amount, trailAmount, signalId) {
        if (this.pendingExecution) {
            return { success: false, error: 'Execution already in progress', blocked: true };
        }

        if (this.lastExecutionTime && (Date.now() - this.lastExecutionTime) < this.minExecutionIntervalMs) {
            return { success: false, error: 'Too soon after last execution', blocked: true };
        }

        try {
            this.pendingExecution = true;
            this.logExecution('short_start', signalId, { amount, trailAmount });

            await this.executeShortOrder(amount, trailAmount);

            await this.wait(1000);
            const posInfo = await this.getPositionInfo(true);

            this.lastExecutionTime = Date.now();
            this.lastExecutedDirection = 'short';
            this.pendingExecution = false;

            this.logExecution('short_complete', signalId, { amount, verified: posInfo.hasPosition });

            return {
                success: true,
                action: 'short',
                verified: posInfo.hasPosition,
                positionInfo: posInfo
            };
        } catch (error) {
            this.pendingExecution = false;
            this.logExecution('short_error', signalId, { error: error.message });
            throw error;
        }
    }

    /**
     * Safe execution wrapper for Quick Long (no extra fluff)
     */
    async safeExecuteQuickLong(amount) {
        if (this.pendingExecution) return { success: false, error: 'Pending' };
        try {
            this.pendingExecution = true;
            await this.executeQuickOrder('long', amount);
            this.lastExecutionTime = Date.now();
            this.pendingExecution = false;
            return { success: true };
        } catch (error) {
            this.pendingExecution = false;
            throw error;
        }
    }

    /**
     * Safe execution wrapper for Quick Short
     */
    async safeExecuteQuickShort(amount) {
        if (this.pendingExecution) return { success: false, error: 'Pending' };
        try {
            this.pendingExecution = true;
            await this.executeQuickOrder('short', amount);
            this.lastExecutionTime = Date.now();
            this.pendingExecution = false;
            return { success: true };
        } catch (error) {
            this.pendingExecution = false;
            throw error;
        }
    }

    /**
     * Minimal execution for quick adjustments
     */
    async executeQuickOrder(direction, amount) {
        const sel = this.config.selectors;
        // Set quantity
        await this.safeSetInputValue(sel.orderInput, amount.toString());
        await this.humanDelay(100, 250);
        // Click button
        const btn = direction === 'long' ? sel.longBtn : sel.shortBtn;
        await this.safeClickElement(btn);
        console.log(`[Nexus] Quick ${direction} executed: ${amount}`);
    }

    /**
     * Safe execution wrapper for closing position
     */
    async safeClosePosition(signalId) {
        if (this.pendingExecution) {
            return { success: false, error: 'Execution already in progress', blocked: true };
        }

        try {
            this.pendingExecution = true;
            this.logExecution('close_start', signalId, {});

            await this.closePosition();

            await this.wait(1000);
            const posInfo = await this.getPositionInfo(true);

            this.lastExecutionTime = Date.now();
            this.pendingExecution = false;

            this.logExecution('close_complete', signalId, { verified: !posInfo.hasPosition });

            return {
                success: true,
                action: 'close',
                verified: !posInfo.hasPosition,
                positionInfo: posInfo
            };
        } catch (error) {
            this.pendingExecution = false;
            this.logExecution('close_error', signalId, { error: error.message });
            throw error;
        }
    }

    /**
     * Try to read position info from the page
     * @param {boolean} forceClick - Whether to force click the positions tab (used for verified execution checks)
     */
    async getPositionInfo(forceClick = false) {
        try {
            if (forceClick) {
                // Navigate to positions tab only when explicitly requested (e.g. execution verification)
                await this.safeClickElement(this.config.selectors.positionsTab);
                await this.wait(300);
            }

            // Check for position count indicator on the screen (non-disruptive, works without clicking)
            const positionTab = document.evaluate(
                this.config.selectors.positionCount,
                document,
                null,
                XPathResult.FIRST_ORDERED_NODE_TYPE,
                null
            ).singleNodeValue;

            if (positionTab) {
                const text = positionTab.textContent || "";
                const match = text.match(/Positions\((\d+)\)/) || text.match(/Open Position\((\d+)\)/) || text.match(/Position\((\d+)\)/);
                if (match) {
                    const count = parseInt(match[1], 10);
                    return {
                        hasPosition: count > 0,
                        positionCount: count,
                        success: true
                    };
                }
            }

            // Fallback: check if any position row exists (only works if we are currently looking at the positions tab)
            const positionRow = document.evaluate(
                this.config.selectors.positionRow,
                document,
                null,
                XPathResult.FIRST_ORDERED_NODE_TYPE,
                null
            ).singleNodeValue;

            if (positionRow) {
                return {
                    hasPosition: true,
                    positionCount: 1,
                    success: true
                };
            }

            // Default fallback if we are not on the tab and can't read the count header
            return {
                hasPosition: false,
                positionCount: 0,
                success: true
            };

        } catch (error) {
            console.warn('[Nexus] Could not read position info:', error);
            return {
                hasPosition: null,
                positionCount: null,
                success: false,
                error: error.message
            };
        }
    }


    /**
     * Wait for specified milliseconds
     * @param {number} ms - Milliseconds to wait
     * @returns {Promise<void>}
     */
    wait(ms) {
        return new Promise(resolve => setTimeout(resolve, ms));
    }

    /**
     * Human-like random delay between min and max ms
     * @param {number} min - Minimum delay in ms
     * @param {number} max - Maximum delay in ms
     * @returns {Promise<void>}
     */
    humanDelay(min = 120, max = 350) {
        const delay = Math.floor(Math.random() * (max - min + 1)) + min;
        return this.wait(delay);
    }

    /**
     * Simulate a realistic mouse click with full event sequence.
     * Fires: focus → pointerdown → mousedown → pointerup → mouseup → click
     * This is required because React's synthetic event system ignores bare click().
     * @param {Element} element - DOM element to click
     */
    async simulateClick(element) {
        // Scroll element into view
        element.scrollIntoView({ behavior: 'instant', block: 'nearest' });
        await this.wait(30);

        // Calculate realistic coordinates from element center
        const rect = element.getBoundingClientRect();
        const x = rect.left + rect.width / 2 + (Math.random() * 4 - 2);
        const y = rect.top + rect.height / 2 + (Math.random() * 4 - 2);

        const commonProps = {
            bubbles: true,
            cancelable: true,
            view: window,
            button: 0,
            buttons: 1,
            clientX: x,
            clientY: y,
            screenX: x + window.screenX,
            screenY: y + window.screenY,
            pointerId: 1,
            pointerType: 'mouse',
            isPrimary: true,
            composed: true
        };

        // Focus the element first
        if (typeof element.focus === 'function') {
            element.focus();
        }

        // Full pointer/mouse event sequence (matches real browser behavior)
        element.dispatchEvent(new PointerEvent('pointerdown', commonProps));
        element.dispatchEvent(new MouseEvent('mousedown', commonProps));

        // Small delay between down and up (like a real human press)
        await this.wait(Math.floor(Math.random() * 60) + 30);

        element.dispatchEvent(new PointerEvent('pointerup', { ...commonProps, buttons: 0 }));
        element.dispatchEvent(new MouseEvent('mouseup', { ...commonProps, buttons: 0 }));
        element.dispatchEvent(new MouseEvent('click', { ...commonProps, buttons: 0 }));
    }

    /**
     * Simulate realistic input value entry compatible with React.
     * Uses the native HTMLInputElement value setter to bypass React's controlled state.
     * @param {Element} element - Input element
     * @param {string} value - Value to set
     */
    async simulateInput(element, value) {
        // Focus and select all existing text
        element.focus();
        element.dispatchEvent(new FocusEvent('focus', { bubbles: true }));
        await this.wait(30);

        // Select all existing content
        if (element.select) {
            element.select();
        } else {
            element.setSelectionRange(0, element.value.length);
        }
        await this.wait(20);

        // Use React-native value setter trick:
        // React overrides the input's value property. We need to call the
        // original HTMLInputElement prototype setter to bypass React's override,
        // then dispatch an event so React picks up the change.
        const nativeSetter = Object.getOwnPropertyDescriptor(
            HTMLInputElement.prototype, 'value'
        )?.set || Object.getOwnPropertyDescriptor(
            HTMLTextAreaElement.prototype, 'value'
        )?.set;

        if (nativeSetter) {
            nativeSetter.call(element, value);
        } else {
            // Fallback if native setter not found
            element.value = value;
        }

        // Dispatch input event that React's onChange handler listens to.
        // Must use InputEvent (not Event) with proper inputType for React 17+.
        element.dispatchEvent(new InputEvent('input', {
            bubbles: true,
            cancelable: true,
            inputType: 'insertText',
            data: value,
            composed: true
        }));

        await this.wait(30);

        // Fire change event for form controls that depend on it
        element.dispatchEvent(new Event('change', { bubbles: true, cancelable: true }));
    }

    /**
     * Safely click an element by XPath (supports fallback arrays)
     * Uses realistic pointer/mouse event simulation for React compatibility.
     * @param {string|Array} selector - XPath selector or array of fallback selectors
     * @returns {Promise<boolean>}
     */
    async safeClickElement(selector) {
        try {
            const result = this.resolveSelector(selector);

            if (result && result.element) {
                await this.simulateClick(result.element);
                await this.humanDelay(150, 350);
                return true;
            }
            console.warn('[Nexus] Element not found for click:', selector);
            return false;
        } catch (error) {
            console.warn('[Nexus] Click failed:', selector, error);
            return false;
        }
    }

    /**
     * Safely set input value (supports fallback arrays)
     * Uses React-compatible input simulation with native value setter.
     * @param {string|Array} selector - XPath selector or array of fallback selectors
     * @param {string} value - Value to set
     * @returns {Promise<boolean>}
     */
    async safeSetInputValue(selector, value) {
        try {
            const result = this.resolveSelector(selector);

            if (result && result.element) {
                await this.simulateInput(result.element, value);
                await this.humanDelay(80, 200);
                return true;
            }
            console.warn('[Nexus] Input element not found:', selector);
            return false;
        } catch (error) {
            console.warn('[Nexus] SetInput failed:', selector, error);
            return false;
        }
    }

    /**
     * Test connection to MEXC page with retries
     * @param {number} maxRetries - Maximum number of retries
     * @returns {Promise<object>}
     */
    async testConnection(maxRetries = 10) {
        let attempts = 0;

        while (attempts < maxRetries) {
            try {
                // Check for key trading elements using resolveSelector for fallback support
                // 1. Order input field
                const orderResult = this.resolveSelector(this.config.selectors.orderInput);
                const hasOrderInput = orderResult?.element;

                // 2. Long button (Open Long)
                const longResult = this.resolveSelector(this.config.selectors.longBtn);
                const hasLongButton = longResult?.element;

                if (hasOrderInput && hasLongButton) {
                    this.isReady = true;
                    return {
                        success: true,
                        message: 'MEXC futures page ready for trading'
                    };
                }

                // If elements not found, wait and retry
                attempts++;
                if (attempts < maxRetries) {
                    console.log(`[Nexus] Waiting for MEXC UI to load... (${attempts}/${maxRetries})`);
                    await this.wait(1000); // Wait 1 second before retry
                }

            } catch (error) {
                console.error(`[Nexus] Connection test attempt ${attempts} failed:`, error);
                attempts++;
                await this.wait(1000);
            }
        }

        return {
            success: false,
            message: 'Trading interface not fully loaded after timeout. Please refresh or check if you are on the correct page.'
        };
    }

    /**
     * Execute Long Order
     * @param {number} amount - Order amount
     * @param {number} trailAmount - Trail amount for stop loss
     */
    async executeLongOrder(amount, trailAmount) {
        try {
            console.log('[Nexus] Executing LONG order:', amount, trailAmount);
            const sel = this.config.selectors;

            // Close any open modals
            await this.safeClickElement(sel.flashClose);
            await this.humanDelay(200, 400);
            await this.safeClickElement(sel.modalClose);
            await this.humanDelay(300, 600);

            // Set quantity and place order
            await this.safeSetInputValue(sel.orderInput, amount.toString());
            await this.humanDelay(400, 800);
            const placed = await this.safeClickElement(sel.longBtn);
            if (!placed) {
                throw new Error("Could not click Open Long button in MEXC DOM");
            }
            await this.humanDelay(800, 1500);

            // Post-order setup: secondary and non-blocking to prevent desync loop cascades!
            try {
                // Handle open orders
                await this.safeClickElement(sel.openOrdersTab);
                await this.humanDelay(300, 600);
                await this.safeClickElement(sel.openOrders1);
                await this.safeClickElement(sel.openOrders2);

                await this.humanDelay(600, 1200);

                // Cancel pending orders
                await this.safeClickElement(sel.cancelAll);
                await this.humanDelay(500, 1000);
                await this.safeClickElement(sel.confirmBtn);
                await this.humanDelay(200, 400);
                await this.safeClickElement(sel.confirmBtnPrimary);
                await this.humanDelay(500, 1000);

                // Set up trailing stop
                await this.safeClickElement(sel.positionsTab);
                await this.humanDelay(300, 600);
                await this.safeClickElement(sel.positions1);
                await this.safeClickElement(sel.positions2);
                await this.humanDelay(400, 800);

                await this.safeSetInputValue(sel.tpslTrailAmountInput, trailAmount.toString());
                await this.humanDelay(200, 400);
                await this.safeSetInputValue(sel.tpslAmountInput, amount.toString());
                await this.humanDelay(300, 600);
                await this.safeClickElement(sel.closeLongBtn);
            } catch (postErr) {
                console.warn("[Nexus] Post-order secondary setup skipped or failed:", postErr.message);
            }

            console.log('[Nexus] Long order executed successfully');
        } catch (error) {
            console.error('[Nexus] Error in executeLongOrder:', error);
            throw error;
        }
    }

    /**
     * Execute Short Order
     * @param {number} amount - Order amount
     * @param {number} trailAmount - Trail amount for stop loss
     */
    async executeShortOrder(amount, trailAmount) {
        try {
            console.log('[Nexus] Executing SHORT order:', amount, trailAmount);
            const sel = this.config.selectors;

            // Close any open modals
            await this.safeClickElement(sel.flashClose);
            await this.humanDelay(200, 400);
            await this.safeClickElement(sel.modalClose);
            await this.humanDelay(300, 600);

            // Set quantity and place order
            await this.safeSetInputValue(sel.orderInput, amount.toString());
            await this.humanDelay(400, 800);
            const placed = await this.safeClickElement(sel.shortBtn);
            if (!placed) {
                throw new Error("Could not click Open Short button in MEXC DOM");
            }
            await this.humanDelay(800, 1500);

            // Post-order setup: secondary and non-blocking
            try {
                // Handle open orders
                await this.safeClickElement(sel.openOrdersTab);
                await this.humanDelay(300, 600);
                await this.safeClickElement(sel.openOrders1);
                await this.safeClickElement(sel.openOrders2);

                await this.humanDelay(600, 1200);

                // Cancel pending orders
                await this.safeClickElement(sel.cancelAll);
                await this.humanDelay(500, 1000);
                await this.safeClickElement(sel.confirmBtn);
                await this.humanDelay(200, 400);
                await this.safeClickElement(sel.confirmBtnPrimary);
                await this.humanDelay(500, 1000);

                // Set up trailing stop
                await this.safeClickElement(sel.positionsTab);
                await this.humanDelay(300, 600);
                await this.safeClickElement(sel.positions1);
                await this.safeClickElement(sel.positions2);
                await this.humanDelay(400, 800);

                await this.safeSetInputValue(sel.tpslTrailAmountInput, trailAmount.toString());
                await this.humanDelay(200, 400);
                await this.safeSetInputValue(sel.tpslAmountInput, amount.toString());
                await this.humanDelay(300, 600);
                await this.safeClickElement(sel.closeShortBtn);
            } catch (postErr) {
                console.warn("[Nexus] Post-order secondary setup skipped or failed:", postErr.message);
            }

            console.log('[Nexus] Short order executed successfully');
        } catch (error) {
            console.error('[Nexus] Error in executeShortOrder:', error);
            throw error;
        }
    }

    /**
     * Close Position
     */
    async closePosition() {
        try {
            console.log('[Nexus] Closing position');
            const sel = this.config.selectors;

            // Navigate to positions
            await this.safeClickElement(sel.positionsTab);
            await this.humanDelay(300, 600);
            await this.safeClickElement(sel.positions1);
            await this.safeClickElement(sel.positions2);
            await this.humanDelay(400, 800);

            // Flash close
            await this.safeClickElement(sel.flashClose);
            await this.humanDelay(300, 600);
            await this.safeClickElement(sel.modalClose);
            await this.humanDelay(200, 400);
            await this.safeClickElement(sel.modalCloseSpan);
            await this.humanDelay(300, 600);

            // Cancel open orders
            await this.safeClickElement(sel.openOrdersTab);
            await this.humanDelay(300, 600);
            await this.safeClickElement(sel.openOrders1);
            await this.safeClickElement(sel.openOrders2);

            await this.humanDelay(800, 1500);

            await this.safeClickElement(sel.cancelAll);
            await this.humanDelay(800, 1500);
            await this.safeClickElement(sel.confirmBtn);
            await this.humanDelay(200, 400);
            await this.safeClickElement(sel.confirmBtnPrimary);
            await this.humanDelay(500, 1000);

            // Navigate back to positions
            await this.safeClickElement(sel.positionsTab);
            await this.humanDelay(300, 600);
            await this.safeClickElement(sel.positions1);
            await this.safeClickElement(sel.positions2);

            console.log('[Nexus] Position closed successfully');
        } catch (error) {
            console.error('[Nexus] Error in closePosition:', error);
            throw error;
        }
    }
}

// Initialize executor when content script loads
const mexcExecutor = new MEXCExecutor();

// Report ready state
mexcExecutor.testConnection().then(result => {
    if (result.success) {
        console.log('[Nexus] MEXC Executor ready');
    } else {
        console.log('[Nexus] MEXC Executor waiting for page...');
    }
});
