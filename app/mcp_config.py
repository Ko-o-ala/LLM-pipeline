"""MCP server configuration management.

This module manages MCP server configurations, allowing dynamic loading
and switching between different MCP servers based on requirements.

Configuration Sources:
1. Environment variables for default servers
2. JSON configuration files
3. Runtime configuration via API

Example Configuration:
    {
        "servers": {
            "filesystem": {
                "type": "stdio",
                "path": "/path/to/filesystem_server.py",
                "args": ["--root", "/data"],
                "description": "File system access server"
            },
            "web_search": {
                "type": "sse",
                "url": "https://mcp.example.com/search",
                "headers": {"Authorization": "Bearer token"},
                "description": "Web search capabilities"
            }
        },
        "default_server": "filesystem"
    }
"""

import json
import logging
import os
from typing import Dict, Any, Optional, List, Tuple
from pathlib import Path

logger = logging.getLogger(__name__)


class MCPConfig:
    """Manages MCP server configurations.
    
    This class handles loading, storing, and accessing MCP server
    configurations from various sources.
    
    Attributes:
        config_file: Path to configuration file
        servers: Dictionary of server configurations
        default_server: Name of default server to use
    """
    
    def __init__(self, config_file: Optional[str] = None):
        """Initialize MCP configuration manager.
        
        Args:
            config_file: Optional path to JSON configuration file
        """
        self.config_file = config_file or os.getenv('MCP_CONFIG_FILE', 'mcp_servers.json')
        self.servers: Dict[str, Dict[str, Any]] = {}
        self.default_server: Optional[str] = None
        
        # Load configurations
        self._load_from_env()
        if os.path.exists(self.config_file):
            self._load_from_file()
    
    def _load_from_env(self) -> None:
        """Load MCP server configurations from environment variables.
        
        Looks for environment variables following the pattern:
        - MCP_SERVER_<NAME>_TYPE: Server type (stdio or sse)
        - MCP_SERVER_<NAME>_PATH: Path for stdio servers
        - MCP_SERVER_<NAME>_URL: URL for SSE servers
        - MCP_SERVER_<NAME>_ARGS: Arguments for stdio servers (comma-separated)
        - MCP_DEFAULT_SERVER: Name of default server
        """
        # Look for MCP server environment variables
        env_servers = {}
        for key in os.environ:
            if key.startswith('MCP_SERVER_') and key.endswith('_TYPE'):
                # Extract server name
                server_name = key[11:-5].lower()  # Remove MCP_SERVER_ and _TYPE
                
                # Get server configuration
                server_type = os.getenv(key)
                server_config = {'type': server_type}
                
                if server_type == 'stdio':
                    path = os.getenv(f'MCP_SERVER_{server_name.upper()}_PATH')
                    if path:
                        server_config['path'] = path
                        
                    args = os.getenv(f'MCP_SERVER_{server_name.upper()}_ARGS')
                    if args:
                        server_config['args'] = args.split(',')
                        
                elif server_type == 'sse':
                    url = os.getenv(f'MCP_SERVER_{server_name.upper()}_URL')
                    if url:
                        server_config['url'] = url
                        
                    # Check for auth headers
                    auth = os.getenv(f'MCP_SERVER_{server_name.upper()}_AUTH')
                    if auth:
                        server_config['headers'] = {'Authorization': auth}
                
                # Add description if available
                desc = os.getenv(f'MCP_SERVER_{server_name.upper()}_DESC')
                if desc:
                    server_config['description'] = desc
                    
                env_servers[server_name] = server_config
                logger.info(f"Loaded MCP server '{server_name}' from environment")
        
        # Update servers with environment configurations
        self.servers.update(env_servers)
        
        # Set default server from environment
        default = os.getenv('MCP_DEFAULT_SERVER')
        if default:
            self.default_server = default
    
    def _load_from_file(self) -> None:
        """Load MCP server configurations from JSON file."""
        try:
            with open(self.config_file, 'r') as f:
                config = json.load(f)
                
            # Load servers
            if 'servers' in config:
                self.servers.update(config['servers'])
                logger.info(f"Loaded {len(config['servers'])} servers from {self.config_file}")
            
            # Set default server if not already set
            if 'default_server' in config and not self.default_server:
                self.default_server = config['default_server']
                
        except Exception as e:
            logger.error(f"Failed to load MCP config from {self.config_file}: {str(e)}")
    
    def get_server_config(self, server_name: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Get configuration for a specific MCP server.
        
        Args:
            server_name: Name of server (uses default if not specified)
            
        Returns:
            Optional[Dict]: Server configuration or None if not found
        """
        if not server_name:
            server_name = self.default_server
            
        if not server_name:
            logger.warning("No server name specified and no default server set")
            return None
            
        if server_name not in self.servers:
            logger.warning(f"Server '{server_name}' not found in configuration")
            return None
            
        return self.servers[server_name].copy()
    
    def add_server(self, name: str, config: Dict[str, Any]) -> None:
        """Add or update a server configuration.
        
        Args:
            name: Server identifier
            config: Server configuration dictionary
        """
        self.servers[name] = config
        logger.info(f"Added/updated MCP server configuration: {name}")
    
    def remove_server(self, name: str) -> bool:
        """Remove a server configuration.
        
        Args:
            name: Server identifier
            
        Returns:
            bool: True if removed, False if not found
        """
        if name in self.servers:
            del self.servers[name]
            logger.info(f"Removed MCP server configuration: {name}")
            return True
        return False
    
    def list_servers(self) -> List[Dict[str, Any]]:
        """List all available server configurations.
        
        Returns:
            List[Dict]: List of server configurations with names
        """
        return [
            {
                'name': name,
                'type': config.get('type'),
                'description': config.get('description', 'No description'),
                'is_default': name == self.default_server
            }
            for name, config in self.servers.items()
        ]
    
    def save_to_file(self, file_path: Optional[str] = None) -> bool:
        """Save current configuration to JSON file.
        
        Args:
            file_path: Optional file path (uses default if not specified)
            
        Returns:
            bool: True if saved successfully
        """
        file_path = file_path or self.config_file
        
        try:
            config = {
                'servers': self.servers,
                'default_server': self.default_server
            }
            
            with open(file_path, 'w') as f:
                json.dump(config, f, indent=2)
                
            logger.info(f"Saved MCP configuration to {file_path}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to save MCP configuration: {str(e)}")
            return False
    
    def validate_server_config(self, config: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
        """Validate a server configuration.
        
        Args:
            config: Server configuration to validate
            
        Returns:
            Tuple[bool, Optional[str]]: (is_valid, error_message)
        """
        # Check required fields
        if 'type' not in config:
            return False, "Server type is required"
            
        server_type = config['type']
        
        if server_type not in ['stdio', 'sse']:
            return False, f"Invalid server type: {server_type}"
            
        if server_type == 'stdio':
            if 'path' not in config:
                return False, "Path is required for stdio servers"
                
            # Check if path exists
            if not os.path.exists(config['path']):
                return False, f"Server script not found: {config['path']}"
                
        elif server_type == 'sse':
            if 'url' not in config:
                return False, "URL is required for SSE servers"
                
            # Basic URL validation
            url = config['url']
            if not url.startswith(('http://', 'https://')):
                return False, "URL must start with http:// or https://"
        
        return True, None


# Global configuration instance
_mcp_config: Optional[MCPConfig] = None


def get_mcp_config() -> MCPConfig:
    """Get global MCP configuration instance.
    
    Returns:
        MCPConfig: Global configuration instance
    """
    global _mcp_config
    if _mcp_config is None:
        _mcp_config = MCPConfig()
    return _mcp_config


def set_mcp_config(config: MCPConfig) -> None:
    """Set global MCP configuration instance.
    
    Args:
        config: Configuration instance to use globally
    """
    global _mcp_config
    _mcp_config = config