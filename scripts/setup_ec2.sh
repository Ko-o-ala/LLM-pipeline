#!/bin/bash

# Voice Assistant EC2 Setup Script
# This script sets up the environment for the voice assistant on EC2

set -e  # Exit on any error

echo "🚀 Starting Voice Assistant EC2 Setup..."

# Update system packages
echo "📦 Updating system packages..."
sudo apt-get update -y
sudo apt-get upgrade -y

# Install Python 3.9+ and pip
echo "🐍 Installing Python and dependencies..."
sudo apt-get install -y python3 python3-pip python3-venv python3-dev

# Install system dependencies for audio processing
echo "🔊 Installing audio processing dependencies..."
sudo apt-get install -y \
    ffmpeg \
    libsndfile1 \
    libasound2-dev \
    portaudio19-dev \
    build-essential \
    pkg-config

# Install Nginx for reverse proxy
echo "🌐 Installing Nginx..."
sudo apt-get install -y nginx

# Install Supervisor for process management
echo "👮 Installing Supervisor..."
sudo apt-get install -y supervisor

# Install Redis (optional but recommended)
echo "🗄️ Installing Redis..."
sudo apt-get install -y redis-server

# Configure Redis
echo "⚙️ Configuring Redis..."
sudo systemctl enable redis-server
sudo systemctl start redis-server

# Create application user
echo "👤 Creating application user..."
if ! id "voiceapp" &>/dev/null; then
    sudo useradd -m -s /bin/bash voiceapp
    sudo usermod -aG sudo voiceapp
fi

# Create application directory
echo "📁 Setting up application directory..."
sudo mkdir -p /opt/voice-assistant
sudo chown voiceapp:voiceapp /opt/voice-assistant

# Setup Python virtual environment
echo "🔧 Setting up Python virtual environment..."
sudo -u voiceapp python3 -m venv /opt/voice-assistant/venv

# Activate virtual environment and install dependencies
echo "📚 Installing Python dependencies..."
sudo -u voiceapp /opt/voice-assistant/venv/bin/pip install --upgrade pip
sudo -u voiceapp /opt/voice-assistant/venv/bin/pip install gunicorn

# Install Node.js and npm (for any frontend build tools)
echo "📦 Installing Node.js..."
curl -fsSL https://deb.nodesource.com/setup_18.x | sudo -E bash -
sudo apt-get install -y nodejs

# Configure firewall
echo "🔥 Configuring firewall..."
sudo ufw allow ssh
sudo ufw allow 80
sudo ufw allow 443
sudo ufw allow 5000  # Flask development port
sudo ufw --force enable

# Create log directories
echo "📝 Creating log directories..."
sudo mkdir -p /var/log/voice-assistant
sudo chown voiceapp:voiceapp /var/log/voice-assistant

# Create SSL certificate directory
echo "🔐 Creating SSL directory..."
sudo mkdir -p /etc/ssl/voice-assistant
sudo chown root:root /etc/ssl/voice-assistant

# Install Let's Encrypt certbot (for SSL certificates)
echo "🔒 Installing Let's Encrypt certbot..."
sudo apt-get install -y certbot python3-certbot-nginx

# Install Docker (optional for containerization)
echo "🐳 Installing Docker..."
sudo apt-get install -y apt-transport-https ca-certificates curl gnupg lsb-release
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /usr/share/keyrings/docker-archive-keyring.gpg
echo "deb [arch=amd64 signed-by=/usr/share/keyrings/docker-archive-keyring.gpg] https://download.docker.com/linux/ubuntu $(lsb_release -cs) stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update -y
sudo apt-get install -y docker-ce docker-ce-cli containerd.io
sudo usermod -aG docker voiceapp

# Install AWS CLI
echo "☁️ Installing AWS CLI..."
curl "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o "awscliv2.zip"
unzip awscliv2.zip
sudo ./aws/install
rm -rf aws awscliv2.zip

# Setup environment file template
echo "⚙️ Creating environment file template..."
sudo -u voiceapp cat > /opt/voice-assistant/.env << 'EOF'
# Flask Configuration
FLASK_ENV=production
SECRET_KEY=change-this-secret-key
FLASK_DEBUG=False

# AWS Configuration
AWS_ACCESS_KEY_ID=your-aws-access-key
AWS_SECRET_ACCESS_KEY=your-aws-secret-key
AWS_REGION=ap-northeast-2

# AWS Bedrock Configuration
BEDROCK_MODEL_ID=anthropic.claude-sonnet-4-20250514-v1:0
BEDROCK_MAX_TOKENS=1024
BEDROCK_TEMPERATURE=0.7

# OpenAI Configuration
OPENAI_API_KEY=your-openai-api-key
OPENAI_TTS_MODEL=tts-1
OPENAI_TTS_VOICE=alloy
OPENAI_WHISPER_MODEL=whisper-1

# Redis Configuration
REDIS_URL=redis://localhost:6379
REDIS_ENABLED=true

# Server Configuration
SERVER_HOST=0.0.0.0
SERVER_PORT=5000
MAX_CONTENT_LENGTH=10485760

# Audio Configuration
AUDIO_SAMPLE_RATE=16000
AUDIO_CHUNK_SIZE=4096
SILENCE_THRESHOLD=500
SILENCE_DURATION=1.5

# Session Configuration
SESSION_TIMEOUT=3600
MAX_CONVERSATION_LENGTH=20
EOF

# Setup systemd service template
echo "🔧 Creating systemd service template..."
sudo cat > /etc/systemd/system/voice-assistant.service << 'EOF'
[Unit]
Description=Voice Assistant Flask Application
After=network.target redis.service

[Service]
Type=exec
User=voiceapp
Group=voiceapp
WorkingDirectory=/opt/voice-assistant
Environment=PATH=/opt/voice-assistant/venv/bin
EnvironmentFile=/opt/voice-assistant/.env
ExecStart=/opt/voice-assistant/venv/bin/gunicorn --worker-class eventlet -w 1 --bind 0.0.0.0:5000 --timeout 300 --keep-alive 10 --max-requests 1000 --preload app:create_app()
ExecReload=/bin/kill -s HUP $MAINPID
Restart=always
RestartSec=5
StandardOutput=journal
StandardError=journal
SyslogIdentifier=voice-assistant

[Install]
WantedBy=multi-user.target
EOF

# Create startup script
echo "🚀 Creating startup script..."
sudo cat > /opt/voice-assistant/start.sh << 'EOF'
#!/bin/bash

# Voice Assistant Startup Script

cd /opt/voice-assistant

# Activate virtual environment
source venv/bin/activate

# Load environment variables
set -a
source .env
set +a

# Start the application
exec gunicorn \
    --worker-class eventlet \
    -w 1 \
    --bind 0.0.0.0:5000 \
    --timeout 300 \
    --keep-alive 10 \
    --max-requests 1000 \
    --preload \
    --access-logfile /var/log/voice-assistant/access.log \
    --error-logfile /var/log/voice-assistant/error.log \
    --log-level info \
    app:create_app()
EOF

sudo chmod +x /opt/voice-assistant/start.sh
sudo chown voiceapp:voiceapp /opt/voice-assistant/start.sh

# Setup log rotation
echo "📝 Setting up log rotation..."
sudo cat > /etc/logrotate.d/voice-assistant << 'EOF'
/var/log/voice-assistant/*.log {
    daily
    missingok
    rotate 52
    compress
    delaycompress
    notifempty
    create 644 voiceapp voiceapp
    postrotate
        systemctl reload voice-assistant
    endscript
}
EOF

# Install useful monitoring tools
echo "📊 Installing monitoring tools..."
sudo apt-get install -y htop iotop nethogs

# Install fail2ban for security
echo "🛡️ Installing fail2ban..."
sudo apt-get install -y fail2ban

# Create fail2ban configuration for the app
sudo cat > /etc/fail2ban/jail.local << 'EOF'
[DEFAULT]
bantime = 3600
findtime = 600
maxretry = 5

[sshd]
enabled = true

[nginx-http-auth]
enabled = true

[nginx-limit-req]
enabled = true
EOF

sudo systemctl enable fail2ban
sudo systemctl start fail2ban

# Setup health check script
echo "🏥 Creating health check script..."
sudo cat > /opt/voice-assistant/health_check.sh << 'EOF'
#!/bin/bash

# Health check script for voice assistant

HEALTH_URL="http://localhost:5000/health"
TIMEOUT=10

# Check if the service is responding
response=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT $HEALTH_URL)

if [ "$response" = "200" ]; then
    echo "✅ Service is healthy"
    exit 0
else
    echo "❌ Service is unhealthy (HTTP $response)"
    exit 1
fi
EOF

sudo chmod +x /opt/voice-assistant/health_check.sh
sudo chown voiceapp:voiceapp /opt/voice-assistant/health_check.sh

# Setup crontab for health monitoring
echo "⏰ Setting up health monitoring cron job..."
(sudo -u voiceapp crontab -l 2>/dev/null; echo "*/5 * * * * /opt/voice-assistant/health_check.sh >> /var/log/voice-assistant/health.log 2>&1") | sudo -u voiceapp crontab -

# Create deployment info file
echo "📋 Creating deployment info..."
sudo cat > /opt/voice-assistant/deployment-info.txt << EOF
Voice Assistant Deployment Information
=====================================

Deployment Date: $(date)
Server: $(hostname)
OS: $(lsb_release -d | cut -f2)
Python: $(python3 --version)
Node.js: $(node --version)
Nginx: $(nginx -v 2>&1)

Application Directory: /opt/voice-assistant
Log Directory: /var/log/voice-assistant
Config File: /opt/voice-assistant/.env

Services:
- voice-assistant (systemd)
- nginx
- redis-server
- supervisor

Important Commands:
- Start: sudo systemctl start voice-assistant
- Stop: sudo systemctl stop voice-assistant
- Status: sudo systemctl status voice-assistant
- Logs: sudo journalctl -u voice-assistant -f
- Health: /opt/voice-assistant/health_check.sh

Next Steps:
1. Copy application files to /opt/voice-assistant/
2. Update .env file with actual API keys
3. Configure nginx (see nginx.conf)
4. Start the service: sudo systemctl enable voice-assistant
5. Setup SSL certificate with certbot
EOF

sudo chown voiceapp:voiceapp /opt/voice-assistant/deployment-info.txt

echo "✅ EC2 setup completed successfully!"
echo ""
echo "📋 Next steps:"
echo "1. Copy your application files to /opt/voice-assistant/"
echo "2. Update /opt/voice-assistant/.env with your API keys"
echo "3. Install Python dependencies: sudo -u voiceapp /opt/voice-assistant/venv/bin/pip install -r requirements.txt"
echo "4. Configure Nginx (copy nginx.conf to /etc/nginx/sites-available/)"
echo "5. Enable and start the service: sudo systemctl enable voice-assistant && sudo systemctl start voice-assistant"
echo "6. Setup SSL certificate: sudo certbot --nginx -d your-domain.com"
echo ""
echo "📖 See deployment-info.txt for more details"