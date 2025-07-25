#!/bin/bash

# Local Development Setup Script
# Quick setup for local development with pip + venv

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

echo "🚀 Setting up local development environment..."

# Check Python version
python_version=$(python3 -c 'import sys; print(".".join(map(str, sys.version_info[:2])))')
echo "🐍 Python version: $python_version"

if [[ $(echo "$python_version 3.8" | awk '{print ($1 >= $2)}') -eq 0 ]]; then
    echo "❌ Python 3.8+ required, found $python_version"
    exit 1
fi

cd "$PROJECT_DIR"

# Create virtual environment
if [ ! -d "venv" ]; then
    echo "📦 Creating virtual environment..."
    python3 -m venv venv
fi

# Activate virtual environment
echo "🔌 Activating virtual environment..."
source venv/bin/activate

# Upgrade pip and install dependencies
echo "📚 Installing dependencies..."
pip install --upgrade pip
pip install -r requirements.txt

# Install development dependencies
echo "🛠️ Installing development dependencies..."
pip install black flake8 mypy pre-commit

# Create .env if it doesn't exist
if [ ! -f ".env" ]; then
    if [ -f ".env.example" ]; then
        echo "⚙️ Creating .env from example..."
        cp .env.example .env
    fi
fi

# Run tests
if [ -d "tests" ]; then
    echo "🧪 Running tests..."
    python -m pytest tests/ -v
fi

echo "✅ Development environment ready!"
echo ""
echo "🚀 To start development:"
echo "  source venv/bin/activate"
echo "  ./scripts/start_server.sh"
echo ""
echo "🧪 To run tests:"
echo "  pytest"
echo ""
echo "🎨 To format code:"
echo "  black app/ tests/"