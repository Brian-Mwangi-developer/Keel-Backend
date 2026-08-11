#!/bin/bash

# Keel Backend Startup Script
# Starts the FastAPI backend with configuration checks

set -e

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

# Config
SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
BACKEND_PORT=${BACKEND_PORT:-8010}
DATAHUB_URL=${DATAHUB_URL:-http://localhost:8080}

# Helper functions
log_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

log_success() {
    echo -e "${GREEN}[OK]${NC} $1"
}

log_warning() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

check_python() {
    if ! command -v python3 &> /dev/null; then
        log_error "Python 3 is not installed or not on PATH"
        exit 1
    fi
    log_success "Python 3 found"
}

check_venv() {
    if [ ! -d ".venv" ]; then
        log_info "Creating Python virtual environment..."
        python3 -m venv .venv
    fi
    log_success "Virtual environment ready"
}

setup_env() {
    if [ ! -f ".env" ]; then
        if [ -f ".env.example" ]; then
            log_warning ".env file not found"
            log_info "Creating .env from .env.example..."
            cp .env.example .env
            log_warning "⚠️  Edit .env and set required variables:"
            log_warning "   - QWEN_API_KEY (for LLM agent)"
            log_warning "   - QWEN_BASE_URL"
            log_warning "   - SLACK_BOT_TOKEN (optional)"
            echo ""
            read -p "Continue anyway? (y/n) " -n 1 -r
            echo
            if [[ ! $REPLY =~ ^[Yy]$ ]]; then
                exit 1
            fi
        else
            log_error ".env.example not found"
            exit 1
        fi
    else
        log_success ".env file found"
    fi
}

check_datahub() {
    log_info "Checking DataHub connectivity at ${DATAHUB_URL}..."
    if curl -s "${DATAHUB_URL}/health" > /dev/null 2>&1; then
        log_success "DataHub is reachable at ${DATAHUB_URL}"
    else
        log_warning "DataHub is not reachable at ${DATAHUB_URL}"
        log_info "Make sure DataHub is running before starting the backend"
        log_info "Start DataHub with: docker run -p 8080:8080 -p 9002:9002 -e DATAHUB_PLAY=true acryldata/datahub-gms:head"
    fi
}

activate_venv() {
    log_info "Activating virtual environment..."
    source .venv/bin/activate
}

install_deps() {
    log_info "Installing Python dependencies..."
    if [ ! -f ".installed" ] || [ "requirements.txt" -nt ".installed" ]; then
        pip install -q -r requirements.txt
        touch .installed
        log_success "Dependencies installed"
    else
        log_success "Dependencies already installed"
    fi
}

start_server() {
    log_info "Starting FastAPI server on port ${BACKEND_PORT}..."
    log_info "Backend will be available at http://localhost:${BACKEND_PORT}"
    log_info "Press Ctrl+C to stop the server"
    echo ""
    uvicorn app.main:app --port ${BACKEND_PORT} --reload
}

show_help() {
    cat << EOF
Keel Backend Startup Script

Usage:
  ./start-backend.sh              # Start the backend
  ./start-backend.sh --help       # Show this help message

Environment Variables:
  BACKEND_PORT         (default: 8010)
  DATAHUB_URL          (default: http://localhost:8080)

Before first run:
  1. Create .env file (copy from .env.example):
     cp .env.example .env
  2. Edit .env with your settings:
     - QWEN_API_KEY (required for agent)
     - QWEN_BASE_URL
     - SLACK_BOT_TOKEN (optional)
  3. Run: ./start-backend.sh

Requirements:
  - Python 3.12+
  - DataHub running at http://localhost:8080

EOF
}

# Main logic
if [ "${1:-}" = "--help" ]; then
    show_help
    exit 0
fi

cd "${SCRIPT_DIR}"

check_python
check_venv
activate_venv
setup_env
check_datahub
install_deps
start_server
