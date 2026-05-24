"""
NEXUS TRADING TERMINAL - LOCAL ML BACKEND
Flask API for advanced machine learning training and inference
"""

from flask import Flask, request, jsonify
from flask_cors import CORS
import tensorflow as tf
import numpy as np
import pandas as pd
import json
import os
import logging
from datetime import datetime

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app)  # Enable CORS for extension communication

# Global variables
models = {}
model_dir = os.path.join(os.path.dirname(__file__), 'models')
training_dir = os.path.join(os.path.dirname(__file__), 'training')

# Ensure directories exist
os.makedirs(model_dir, exist_ok=True)
os.makedirs(training_dir, exist_ok=True)


# ============================================
# HEALTH & INFO ENDPOINTS
# ============================================

@app.route('/api/health', methods=['GET'])
def health_check():
    """Health check endpoint"""
    return jsonify({
        'status': 'ok',
        'timestamp': datetime.now().isoformat(),
        'models_loaded': list(models.keys()),
        'model_count': len(models)
    })


@app.route('/api/models', methods=['GET'])
def list_models():
    """List all available models"""
    model_info = []
    for name, model in models.items():
        model_info.append({
            'name': name,
            'type': model.__class__.__name__,
            'input_shape': model.input_shape,
            'output_shape': model.output_shape
        })
    return jsonify({
        'models': model_info,
        'count': len(models)
    })


# ============================================
# PREDICTION ENDPOINTS
# ============================================

@app.route('/api/predict/pattern', methods=['POST'])
def predict_pattern():
    """Predict candlestick patterns"""
    try:
        data = request.json
        candles = np.array(data.get('candles', []))
        
        if 'pattern_recognizer' not in models:
            return jsonify({'error': 'Pattern model not loaded'}), 404
        
        # Preprocess and predict
        model = models['pattern_recognizer']
        prediction = model.predict(candles, verbose=0)
        
        patterns = [
            'doji', 'hammer', 'shooting_star',
            'bullish_engulfing', 'bearish_engulfing',
            'harami', 'morning_star', 'evening_star',
            'three_white_soldiers', 'three_black_crows'
        ]
        
        results = {}
        for i, pattern in enumerate(patterns):
            results[pattern] = {
                'probability': float(prediction[0][i]),
                'detected': bool(prediction[0][i] > 0.65)
            }
        
        return jsonify({
            'success': True,
            'patterns': results,
            'dominant_pattern': patterns[np.argmax(prediction[0])],
            'confidence': float(np.max(prediction[0])),
            'model': 'pattern_recognizer'
        })
        
    except Exception as e:
        logger.error(f'Pattern prediction error: {str(e)}')
        return jsonify({'error': str(e)}), 500


@app.route('/api/predict/regime', methods=['POST'])
def predict_regime():
    """Predict market regime"""
    try:
        data = request.json
        features = np.array(data.get('features', []))
        
        if 'regime_classifier' not in models:
            return jsonify({'error': 'Regime model not loaded'}), 404
        
        model = models['regime_classifier']
        prediction = model.predict(features.reshape(1, -1), verbose=0)
        
        regimes = [
            'strong_uptrend', 'weak_uptrend',
            'ranging',
            'weak_downtrend', 'strong_downtrend',
            'volatile'
        ]
        
        results = {}
        for i, regime in enumerate(regimes):
            results[regime] = {
                'probability': float(prediction[0][i]),
                'detected': bool(prediction[0][i] > 0.5)
            }
        
        return jsonify({
            'success': True,
            'regimes': results,
            'current_regime': regimes[np.argmax(prediction[0])],
            'confidence': float(np.max(prediction[0])),
            'model': 'regime_classifier'
        })
        
    except Exception as e:
        logger.error(f'Regime prediction error: {str(e)}')
        return jsonify({'error': str(e)}), 500


# ============================================
# TRAINING ENDPOINTS
# ============================================

@app.route('/api/train/pattern', methods=['POST'])
def train_pattern_model():
    """Train pattern recognition model"""
    try:
        data = request.json
        training_data = data.get('data', [])
        epochs = data.get('epochs', 50)
        batch_size = data.get('batch_size', 32)
        
        if not training_data:
            return jsonify({'error': 'No training data provided'}), 400
        
        # Generate and train model
        model = create_pattern_model()
        
        X_train = np.array([item['features'] for item in training_data])
        y_train = np.array([item['label'] for item in training_data])
        
        history = model.fit(
            X_train, y_train,
            epochs=epochs,
            batch_size=batch_size,
            validation_split=0.2,
            verbose=1
        )
        
        # Save model
        model_path = os.path.join(model_dir, 'pattern-model.keras')
        model.save(model_path)
        models['pattern_recognizer'] = model
        
        # Also export for TensorFlow.js
        export_path = os.path.join(model_dir, 'pattern-model')
        tf.saved_model.save(model, export_path)
        
        return jsonify({
            'success': True,
            'message': 'Pattern model trained successfully',
            'final_loss': float(history.history['loss'][-1]),
            'final_accuracy': float(history.history['accuracy'][-1]),
            'model_path': model_path
        })
        
    except Exception as e:
        logger.error(f'Pattern training error: {str(e)}')
        return jsonify({'error': str(e)}), 500


@app.route('/api/train/regime', methods=['POST'])
def train_regime_model():
    """Train regime classification model"""
    try:
        data = request.json
        training_data = data.get('data', [])
        epochs = data.get('epochs', 50)
        batch_size = data.get('batch_size', 32)
        
        if not training_data:
            return jsonify({'error': 'No training data provided'}), 400
        
        # Generate and train model
        model = create_regime_model()
        
        X_train = np.array([item['features'] for item in training_data])
        y_train = np.array([item['label'] for item in training_data])
        
        history = model.fit(
            X_train, y_train,
            epochs=epochs,
            batch_size=batch_size,
            validation_split=0.2,
            verbose=1
        )
        
        # Save model
        model_path = os.path.join(model_dir, 'regime-model.keras')
        model.save(model_path)
        models['regime_classifier'] = model
        
        # Also export for TensorFlow.js
        export_path = os.path.join(model_dir, 'regime-model')
        tf.saved_model.save(model, export_path)
        
        return jsonify({
            'success': True,
            'message': 'Regime model trained successfully',
            'final_loss': float(history.history['loss'][-1]),
            'final_accuracy': float(history.history['accuracy'][-1]),
            'model_path': model_path
        })
        
    except Exception as e:
        logger.error(f'Regime training error: {str(e)}')
        return jsonify({'error': str(e)}), 500


# ============================================
# MODEL MANAGEMENT
# ============================================

@app.route('/api/models/load', methods=['POST'])
def load_models():
    """Load all available models from disk"""
    try:
        load_all_models()
        return jsonify({
            'success': True,
            'models_loaded': list(models.keys()),
            'count': len(models)
        })
    except Exception as e:
        logger.error(f'Model loading error: {str(e)}')
        return jsonify({'error': str(e)}), 500


@app.route('/api/models/export', methods=['POST'])
def export_model():
    """Export model for TensorFlow.js"""
    try:
        data = request.json
        model_name = data.get('model')
        
        if model_name not in models:
            return jsonify({'error': f'Model {model_name} not found'}), 404
        
        model = models[model_name]
        export_path = os.path.join(model_dir, f'{model_name}_tfjs')
        
        # Convert to TensorFlow.js format
        import tensorflowjs as tfjs
        tfjs.converters.save_keras_model(model, export_path)
        
        return jsonify({
            'success': True,
            'message': f'Model exported to {export_path}',
            'path': export_path
        })
        
    except Exception as e:
        logger.error(f'Model export error: {str(e)}')
        return jsonify({'error': str(e)}), 500


# ============================================
# HELPER FUNCTIONS
# ============================================

def create_pattern_model():
    """Create pattern recognition model architecture"""
    model = tf.keras.Sequential([
        tf.keras.layers.LSTM(64, input_shape=(3, 8), return_sequences=True),
        tf.keras.layers.Dropout(0.3),
        tf.keras.layers.LSTM(32),
        tf.keras.layers.Dropout(0.3),
        tf.keras.layers.Dense(16, activation='relu'),
        tf.keras.layers.Dense(10, activation='softmax')  # 10 pattern classes
    ])
    
    model.compile(
        optimizer='adam',
        loss='categorical_crossentropy',
        metrics=['accuracy']
    )
    
    return model


def create_regime_model():
    """Create regime classification model architecture"""
    model = tf.keras.Sequential([
        tf.keras.layers.Dense(128, activation='relu', input_shape=(16,)),
        tf.keras.layers.Dropout(0.3),
        tf.keras.layers.Dense(64, activation='relu'),
        tf.keras.layers.Dropout(0.3),
        tf.keras.layers.Dense(32, activation='relu'),
        tf.keras.layers.Dense(6, activation='softmax')  # 6 regime classes
    ])
    
    model.compile(
        optimizer='adam',
        loss='categorical_crossentropy',
        metrics=['accuracy']
    )
    
    return model


def load_all_models():
    """Load all models from disk"""
    global models
    
    # Load pattern recognizer
    pattern_path = os.path.join(model_dir, 'pattern-model.keras')
    if os.path.exists(pattern_path):
        try:
            models['pattern_recognizer'] = tf.keras.models.load_model(pattern_path)
            logger.info('Loaded pattern recognizer model')
        except Exception as e:
            logger.warning(f'Failed to load pattern model: {e}')
    
    # Load regime classifier
    regime_path = os.path.join(model_dir, 'regime-model.keras')
    if os.path.exists(regime_path):
        try:
            models['regime_classifier'] = tf.keras.models.load_model(regime_path)
            logger.info('Loaded regime classifier model')
        except Exception as e:
            logger.warning(f'Failed to load regime model: {e}')
    
    logger.info(f'Loaded {len(models)} models')


# ============================================
# APPLICATION STARTUP
# ============================================

if __name__ == '__main__':
    # Load existing models on startup
    load_all_models()
    
    # Run Flask app
    app.run(
        host='localhost',
        port=5000,
        debug=True,
        threaded=True
    )