#!/bin/bash

# Create new tmux session
tmux new-session -d -s llm_pipeline

# Window 1: Run the main application
tmux send-keys -t llm_pipeline:0 'uv run run.py' Enter

# Create second window for MCP server
tmux new-window -t llm_pipeline -n 'mcp_server'
tmux send-keys -t llm_pipeline:1 'uv run mcp_servers/kooala_server.py' Enter

# Select window 0 before attaching
tmux select-window -t llm_pipeline:0

# Attach to the session
tmux attach-session -t llm_pipeline
