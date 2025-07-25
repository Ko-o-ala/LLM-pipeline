#!/bin/bash

# Voice Assistant Server Startup Script
# This script starts the voice assistant server locally or in development

set -e  # Exit on any error

# Configuration
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
VENV_DIR="$PROJECT_DIR/venv"
ENV_FILE="$PROJECT_DIR/.env"

# Colors for output
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

# Function to print colored output
print_status() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

print_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

print_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# Check if we're in the right directory
if [ ! -f "$PROJECT_DIR/requirements.txt" ]; then
    print_error "requirements.txt not found in $PROJECT_DIR"
    print_error "Please run this script from the project root directory"
    exit 1
fi

# Create virtual environment if it doesn't exist
if [ ! -d "$VENV_DIR" ]; then
    print_status "Creating Python virtual environment..."
    python3 -m venv "$VENV_DIR"
fi

# Activate virtual environment
print_status "Activating virtual environment..."
source "$VENV_DIR/bin/activate"

# Upgrade pip and install dependencies
print_status "Installing/updating dependencies..."
pip install --upgrade pip
pip install -r requirements.txt

# Check if .env file exists
if [ ! -f "$ENV_FILE" ]; then
    if [ -f "$PROJECT_DIR/.env.example" ]; then
        print_warning ".env file not found, copying from .env.example"
        cp "$PROJECT_DIR/.env.example" "$ENV_FILE"
        print_warning "Please update $ENV_FILE with your actual API keys before running"
    else
        print_warning ".env file not found and no .env.example available"
        print_warning "Creating basic .env file..."
        cat > "$ENV_FILE" << 'EOF'
# Flask Configuration
FLASK_ENV=development
FLASK_DEBUG=True
SECRET_KEY=dev-secret-key-change-in-production

# Server Configuration
SERVER_HOST=127.0.0.1
SERVER_PORT=5000

# AWS Configuration (update with your keys)
AWS_ACCESS_KEY_ID=your-aws-access-key
AWS_SECRET_ACCESS_KEY=your-aws-secret-key
AWS_REGION=ap-northeast-2
BEDROCK_MODEL_ID=anthropic.claude-sonnet-4-20250514-v1:0

# OpenAI Configuration (update with your key)
OPENAI_API_KEY=your-openai-api-key

# Redis Configuration (optional)
REDIS_URL=redis://localhost:6379
REDIS_ENABLED=false

# Audio Configuration
AUDIO_SAMPLE_RATE=16000
AUDIO_CHUNK_SIZE=4096

# Session Configuration
SESSION_TIMEOUT=3600
EOF
        print_warning "Please update $ENV_FILE with your actual API keys"
    fi
fi

# Load environment variables
print_status "Loading environment variables..."
set -a
source "$ENV_FILE"
set +a

# Set Python path
export PYTHONPATH="$PROJECT_DIR:$PYTHONPATH"

# Check if Redis is required and running
if [ "${REDIS_ENABLED:-false}" = "true" ]; then
    print_status "Checking Redis connection..."
    if command -v redis-cli >/dev/null 2>&1; then
        if ! redis-cli ping >/dev/null 2>&1; then
            print_warning "Redis is enabled but not responding"
            print_warning "Start Redis with: redis-server"
        else
            print_status "Redis is running"
        fi
    else
        print_warning "Redis is enabled but redis-cli not found"
        print_warning "Install Redis with: sudo apt-get install redis-server"
    fi
fi

# Run tests if available
if [ -d "$PROJECT_DIR/tests" ] && [ "$1" != "--skip-tests" ]; then
    print_status "Running tests..."
    python -m pytest tests/ -v --tb=short || {
        print_warning "Some tests failed"
        read -p "Continue with server startup? (y/N): " -n 1 -r
        echo
        if [[ ! $REPLY =~ ^[Yy]$ ]]; then
            print_error "Aborting startup due to test failures"
            exit 1
        fi
    }
fi

# Change to project directory
cd "$PROJECT_DIR"

# Choose server type based on environment
if [ "${FLASK_ENV:-development}" = "production" ]; then
    print_status "Starting production server with Gunicorn..."
    exec gunicorn \
        --worker-class eventlet \
        -w 1 \
        --bind "${SERVER_HOST:-0.0.0.0}:${SERVER_PORT:-5000}" \
        --timeout 300 \
        --keep-alive 10 \
        --max-requests 1000 \
        --preload \
        --access-logfile - \
        --error-logfile - \
        --log-level info \
        "app:create_app()"
else
    print_status "Starting development server..."
    print_status "Server will be available at: http://${SERVER_HOST:-127.0.0.1}:${SERVER_PORT:-5000}"
    print_status "Press Ctrl+C to stop the server"
    
    # Start Flask development server
    python -c "
import sys
sys.path.insert(0, '.')
from app import create_app

app = create_app()
app.run(
    host='${SERVER_HOST:-127.0.0.1}',
    port=${SERVER_PORT:-5000},
    debug=${FLASK_DEBUG:-True}
)
"
fi