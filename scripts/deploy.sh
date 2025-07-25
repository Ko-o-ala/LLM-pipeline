#!/bin/bash

# Voice Assistant Deployment Script
# This script deploys the voice assistant application to EC2

set -e  # Exit on any error

echo "🚀 Starting Voice Assistant Deployment..."

# Configuration
APP_DIR="/opt/voice-assistant"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
USER="voiceapp"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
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

# Check if running as root or with sudo
if [ "$EUID" -ne 0 ]; then
    print_error "Please run this script with sudo"
    exit 1
fi

# Verify application directory exists
if [ ! -d "$APP_DIR" ]; then
    print_error "Application directory $APP_DIR does not exist"
    print_error "Please run setup_ec2.sh first"
    exit 1
fi

# Stop the service if running
print_status "Stopping voice-assistant service..."
systemctl stop voice-assistant 2>/dev/null || true

# Create backup of current deployment
if [ -d "$APP_DIR/app" ]; then
    print_status "Creating backup of current deployment..."
    sudo -u $USER cp -r "$APP_DIR/app" "$APP_DIR/app.backup.$(date +%Y%m%d_%H%M%S)" 2>/dev/null || true
fi

# Copy application files
print_status "Copying application files..."
sudo -u $USER mkdir -p "$APP_DIR/app"
sudo -u $USER cp -r "$REPO_DIR/app/"* "$APP_DIR/app/"
sudo -u $USER cp -r "$REPO_DIR/static" "$APP_DIR/"
sudo -u $USER cp "$REPO_DIR/requirements.txt" "$APP_DIR/"

# Copy configuration files if they don't exist
if [ ! -f "$APP_DIR/.env" ]; then
    print_status "Copying environment configuration..."
    sudo -u $USER cp "$REPO_DIR/.env.example" "$APP_DIR/.env"
    print_warning "Please update $APP_DIR/.env with your actual API keys"
fi

# Activate virtual environment and install dependencies
print_status "Installing Python dependencies..."
sudo -u $USER bash -c "
    cd $APP_DIR
    source venv/bin/activate
    pip install --upgrade pip
    pip install -r requirements.txt
"

# Run tests if available
if [ -d "$REPO_DIR/tests" ]; then
    print_status "Running tests..."
    sudo -u $USER bash -c "
        cd $APP_DIR
        source venv/bin/activate
        export PYTHONPATH=$APP_DIR:$PYTHONPATH
        if [ -f $REPO_DIR/pytest.ini ]; then
            cp $REPO_DIR/pytest.ini .
        fi
        if [ -d $REPO_DIR/tests ]; then
            cp -r $REPO_DIR/tests .
        fi
        python -m pytest tests/ -v || echo 'Some tests failed, continuing deployment...'
    " || print_warning "Tests failed or not available, continuing deployment..."
fi

# Set proper permissions
print_status "Setting file permissions..."
chown -R $USER:$USER "$APP_DIR"
chmod +x "$APP_DIR/start.sh" 2>/dev/null || true
chmod +x "$APP_DIR/health_check.sh" 2>/dev/null || true

# Copy nginx configuration if it exists
if [ -f "$REPO_DIR/nginx.conf" ]; then
    print_status "Updating nginx configuration..."
    cp "$REPO_DIR/nginx.conf" "/etc/nginx/sites-available/voice-assistant"
    ln -sf "/etc/nginx/sites-available/voice-assistant" "/etc/nginx/sites-enabled/"
    nginx -t && systemctl reload nginx
elif [ -f "$REPO_DIR/voice-assistant/nginx.conf" ]; then
    print_status "Updating nginx configuration..."
    cp "$REPO_DIR/voice-assistant/nginx.conf" "/etc/nginx/sites-available/voice-assistant"
    ln -sf "/etc/nginx/sites-available/voice-assistant" "/etc/nginx/sites-enabled/"
    nginx -t && systemctl reload nginx
fi

# Copy supervisor configuration if it exists
if [ -f "$REPO_DIR/supervisord.conf" ]; then
    print_status "Updating supervisor configuration..."
    cp "$REPO_DIR/supervisord.conf" "/etc/supervisor/conf.d/voice-assistant.conf"
    supervisorctl reread
    supervisorctl update
elif [ -f "$REPO_DIR/voice-assistant/supervisord.conf" ]; then
    print_status "Updating supervisor configuration..."
    cp "$REPO_DIR/voice-assistant/supervisord.conf" "/etc/supervisor/conf.d/voice-assistant.conf"
    supervisorctl reread
    supervisorctl update
fi

# Reload systemd and enable service
print_status "Configuring systemd service..."
systemctl daemon-reload
systemctl enable voice-assistant

# Start the service
print_status "Starting voice-assistant service..."
systemctl start voice-assistant

# Wait a moment for service to start
sleep 5

# Check service status
if systemctl is-active --quiet voice-assistant; then
    print_status "✅ Voice assistant service started successfully"
else
    print_error "❌ Failed to start voice assistant service"
    print_error "Check logs with: sudo journalctl -u voice-assistant -f"
    exit 1
fi

# Run health check
if [ -f "$APP_DIR/health_check.sh" ]; then
    print_status "Running health check..."
    sleep 10  # Give service time to fully start
    if sudo -u $USER "$APP_DIR/health_check.sh"; then
        print_status "✅ Health check passed"
    else
        print_warning "⚠️ Health check failed - service may need time to initialize"
    fi
fi

# Display service information
print_status "Deployment completed successfully!"
echo ""
echo "📋 Service Information:"
echo "  Status: $(systemctl is-active voice-assistant)"
echo "  Logs: sudo journalctl -u voice-assistant -f"
echo "  Config: $APP_DIR/.env"
echo "  Health: $APP_DIR/health_check.sh"
echo ""
echo "🌐 Service URLs:"
echo "  Application: http://localhost:5000"
echo "  Health Check: http://localhost:5000/health"
echo ""
echo "🔧 Management Commands:"
echo "  Start: sudo systemctl start voice-assistant"
echo "  Stop: sudo systemctl stop voice-assistant"
echo "  Restart: sudo systemctl restart voice-assistant"
echo "  Status: sudo systemctl status voice-assistant"
echo ""

# Show current status
print_status "Current service status:"
systemctl status voice-assistant --no-pager -l

print_status "🎉 Deployment completed!"