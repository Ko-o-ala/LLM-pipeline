#!/bin/bash

# Create new tmux session
tmux new-session -d -s llm_pipeline

# Window 1: Run the main application
tmux send-keys -t llm_pipeline:0 'uv run gunicorn --worker-class gthread --threads 10 --workers 1 --timeout 120 -b 0.0.0.0:5000 "app:create_app()"' Enter

# Select window 0 before attaching
tmux select-window -t llm_pipeline:0

# Attach to the session
tmux attach-session -t llm_pipeline
