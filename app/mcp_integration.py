"""MCP (Model Context Protocol) integration for enhanced LLM capabilities.

This module provides integration with MCP servers to extend AWS Bedrock Claude
with access to external tools and resources. MCP enables standardized
communication between LLMs and external systems.

Key Features:
1. MCP Server Connection: Manage connections to MCP servers via stdio/SSE
2. Tool Discovery: Automatically discover available tools from MCP servers
3. Bedrock Integration: Convert MCP tools to Bedrock Converse API format
4. Tool Execution: Execute MCP tools and handle responses
5. Session Management: Handle MCP sessions with proper cleanup

Architecture:
- Uses official MCP Python SDK for protocol implementation
- Supports stdio and SSE transport mechanisms
- Integrates with AWS Bedrock Converse API for tool calling
- Manages async connections with proper cleanup

Configuration:
    MCP_ENABLED: Enable/disable MCP integration (default: true)
    MCP_SERVER_PATH: Path to MCP server script or executable
    MCP_SERVER_TYPE: Transport type (stdio, sse)
    MCP_SERVER_URL: URL for SSE-based MCP servers

Example:
    mcp_integration = MCPIntegration()
    await mcp_integration.connect_to_server("/path/to/mcp_server.py")
    tools = mcp_integration.convert_tools_to_bedrock_format()
"""

import json
import logging
import asyncio
import threading
from typing import Dict, List, Any, Optional, Tuple
from contextlib import AsyncExitStack
from concurrent.futures import Future
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.sse import sse_client
import httpx

logger = logging.getLogger(__name__)


class MCPIntegration:
    """Manages MCP server connections for enhanced LLM capabilities.
    
    This class provides a bridge between MCP servers and AWS Bedrock,
    allowing Claude to access external tools and resources through the
    Model Context Protocol.
    
    Attributes:
        session: Active MCP client session
        exit_stack: Context manager for proper resource cleanup
        available_tools: Dictionary of discovered MCP tools
        available_resources: Dictionary of available MCP resources
        available_prompts: Dictionary of available MCP prompts
        transport_type: Type of transport (stdio or sse)
    """
    
    def __init__(self):
        """Initialize MCP integration manager."""
        self.session: Optional[ClientSession] = None
        self.exit_stack = AsyncExitStack()
        self.available_tools: Dict[str, Any] = {}
        self.available_resources: Dict[str, Any] = {}
        self.available_prompts: Dict[str, Any] = {}
        self.transport_type: Optional[str] = None
        self._connected: bool = False
        
        # Event loop management for persistent connection
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.loop_thread: Optional[threading.Thread] = None
        self.loop_ready = threading.Event()
        
    def connect_to_stdio_server_sync(self, server_script_path: str,
                                    args: Optional[List[str]] = None,
                                    env: Optional[Dict[str, str]] = None) -> None:
        """Synchronously connect to an MCP server (wrapper for async method).
        
        This ensures the connection is established in the persistent event loop.
        
        Args:
            server_script_path: Path to the MCP server script or executable
            args: Additional command-line arguments for the server
            env: Environment variables to pass to the server process
        """
        self._ensure_event_loop()
        
        # Schedule the connection in the background loop
        future = asyncio.run_coroutine_threadsafe(
            self.connect_to_stdio_server(server_script_path, args, env),
            self.loop
        )
        
        # Wait for connection to complete
        future.result(timeout=10)
    
    async def connect_to_stdio_server(self, server_script_path: str, 
                                     args: Optional[List[str]] = None,
                                     env: Optional[Dict[str, str]] = None) -> None:
        """Connect to an MCP server via stdio transport.
        
        Establishes a connection to an MCP server that communicates via
        standard input/output streams. This is suitable for local servers
        or scripts.
        
        Args:
            server_script_path: Path to the MCP server script or executable
            args: Additional command-line arguments for the server
            env: Environment variables to pass to the server process
            
        Raises:
            ConnectionError: If connection to server fails
            ValueError: If already connected to a server
        """
        if self._connected:
            raise ValueError("Already connected to an MCP server")
            
        try:
            # Prepare server parameters
            server_params = StdioServerParameters(
                command="python",
                args=[server_script_path] + (args or []),
                env=env
            )
            
            # Establish connection
            stdio_transport = await self.exit_stack.enter_async_context(
                stdio_client(server_params)
            )
            read_stream, write_stream = stdio_transport
            
            # Create session
            self.session = await self.exit_stack.enter_async_context(
                ClientSession(read_stream, write_stream)
            )
            
            # Initialize session
            await self.session.initialize()
            
            # Discover available capabilities
            await self._discover_capabilities()
            
            self.transport_type = "stdio"
            self._connected = True
            
            logger.info(f"Connected to MCP stdio server: {server_script_path}")
            logger.info(f"Available tools: {len(self.available_tools)}")
            logger.info(f"Available resources: {len(self.available_resources)}")
            logger.info(f"Available prompts: {len(self.available_prompts)}")
            
        except Exception as e:
            logger.error(f"Failed to connect to MCP stdio server: {str(e)}")
            await self.cleanup()
            raise ConnectionError(f"MCP connection failed: {str(e)}")
    
    async def connect_to_sse_server(self, server_url: str,
                                   headers: Optional[Dict[str, str]] = None) -> None:
        """Connect to an MCP server via Server-Sent Events (SSE).
        
        Establishes a connection to a remote MCP server that communicates
        via SSE. This is suitable for cloud-based or remote servers.
        
        Args:
            server_url: URL of the SSE-based MCP server
            headers: Optional HTTP headers for authentication
            
        Raises:
            ConnectionError: If connection to server fails
            ValueError: If already connected to a server
        """
        if self._connected:
            raise ValueError("Already connected to an MCP server")
            
        try:
            # Create HTTP client
            http_client = httpx.AsyncClient(headers=headers)
            
            # Establish SSE connection
            sse_transport = await self.exit_stack.enter_async_context(
                sse_client(server_url, http_client)
            )
            read_stream, write_stream = sse_transport
            
            # Create session
            self.session = await self.exit_stack.enter_async_context(
                ClientSession(read_stream, write_stream)
            )
            
            # Initialize session
            await self.session.initialize()
            
            # Discover available capabilities
            await self._discover_capabilities()
            
            self.transport_type = "sse"
            self._connected = True
            
            logger.info(f"Connected to MCP SSE server: {server_url}")
            logger.info(f"Available tools: {len(self.available_tools)}")
            logger.info(f"Available resources: {len(self.available_resources)}")
            logger.info(f"Available prompts: {len(self.available_prompts)}")
            
        except Exception as e:
            logger.error(f"Failed to connect to MCP SSE server: {str(e)}")
            await self.cleanup()
            raise ConnectionError(f"MCP SSE connection failed: {str(e)}")
    
    async def _discover_capabilities(self) -> None:
        """Discover available tools, resources, and prompts from MCP server.
        
        Queries the connected MCP server for its available capabilities
        and stores them for later use.
        """
        if not self.session:
            return
            
        try:
            # Get available tools
            tools_response = await self.session.list_tools()
            for tool in tools_response.tools:
                self.available_tools[tool.name] = tool
                logger.debug(f"Discovered tool: {tool.name}")
            
            # Get available resources
            resources_response = await self.session.list_resources()
            for resource in resources_response.resources:
                self.available_resources[resource.uri] = resource
                logger.debug(f"Discovered resource: {resource.uri}")
            
            # Get available prompts
            prompts_response = await self.session.list_prompts()
            for prompt in prompts_response.prompts:
                self.available_prompts[prompt.name] = prompt
                logger.debug(f"Discovered prompt: {prompt.name}")
                
        except Exception as e:
            logger.warning(f"Error discovering MCP capabilities: {str(e)}")
    
    def convert_tools_to_bedrock_format(self) -> List[Dict[str, Any]]:
        """Convert MCP tools to AWS Bedrock Converse API format.
        
        Transforms MCP tool definitions into the format expected by
        AWS Bedrock's Converse API for tool calling.
        
        Returns:
            List[Dict]: Tools formatted for Bedrock Converse API
        """
        bedrock_tools = []
        
        for tool_name, tool in self.available_tools.items():
            # Build tool specification for Bedrock
            bedrock_tool = {
                "toolSpec": {
                    "name": tool_name,
                    "description": tool.description or f"MCP tool: {tool_name}",
                    "inputSchema": {
                        "json": tool.inputSchema if tool.inputSchema else {
                            "type": "object",
                            "properties": {},
                            "required": []
                        }
                    }
                }
            }
            bedrock_tools.append(bedrock_tool)
            
        return bedrock_tools

    def _run_event_loop(self):
        """Run the event loop in a separate thread."""
        asyncio.set_event_loop(self.loop)
        self.loop_ready.set()
        self.loop.run_forever()
    
    def _ensure_event_loop(self):
        """Ensure the event loop is running."""
        if not self.loop or not self.loop.is_running():
            self.loop = asyncio.new_event_loop()
            self.loop_thread = threading.Thread(target=self._run_event_loop, daemon=True, name="mcp-loop")
            self.loop_thread.start()
            self.loop_ready.wait()  # Wait for loop to be ready
    
    def execute_tool_sync(
            self, tool_name: str,
            arguments: Dict[str, Any],
            session_context: Optional[Dict[str, Any]] = None) -> str:
        """Synchronously execute a tool (wrapper for async execute_tool).
        
        This method allows synchronous code to call MCP tools by managing
        the async execution in the background event loop.
        
        Args:
            tool_name: Name of the MCP tool to execute
            arguments: Arguments to pass to the tool
            session_context: Optional context (e.g., auth tokens)
            
        Returns:
            str: Tool execution result as text
        """
        self._ensure_event_loop()
        
        # Schedule the async execution in the background loop
        future = asyncio.run_coroutine_threadsafe(
            self._execute_tool_internal(tool_name, arguments, session_context),
            self.loop
        )
        
        # Wait for result with timeout
        return future.result(timeout=30)
    
    async def execute_tool(
            self, tool_name: str,
            arguments: Dict[str, Any],
            session_context: Optional[Dict[str, Any]] = None) -> str:
        """Execute a tool with optional session context.
        
        Calls a specific MCP tool with the provided arguments and
        returns the result as a string.
        
        This method intelligently handles event loop contexts:
        - If called from the MCP's event loop, executes directly
        - If called from a different event loop, delegates to the MCP loop
        
        Args:
            tool_name: Name of the MCP tool to execute
            arguments: Arguments to pass to the tool
            session_context: Optional context (e.g., auth tokens)
            
        Returns:
            str: Tool execution result as text
            
        Raises:
            ValueError: If not connected or tool not found
            RuntimeError: If tool execution fails
        """
        # Check if we're in the correct event loop
        try:
            current_loop = asyncio.get_running_loop()
            if self.loop and current_loop != self.loop:
                # We're in a different event loop, use sync method
                logger.debug(f"Executing tool '{tool_name}' via sync wrapper (different event loop)")
                return self.execute_tool_sync(tool_name, arguments, session_context)
        except RuntimeError:
            # No event loop running, use sync method
            logger.debug(f"Executing tool '{tool_name}' via sync wrapper (no event loop)")
            return self.execute_tool_sync(tool_name, arguments, session_context)
        
        # We're in the correct loop or don't have a persistent loop yet
        return await self._execute_tool_internal(tool_name, arguments, session_context)
    
    async def _execute_tool_internal(
            self, tool_name: str,
            arguments: Dict[str, Any],
            session_context: Optional[Dict[str, Any]] = None) -> str:
        """Internal method to execute tool in the MCP event loop.
        
        This is the actual implementation that runs in the MCP's event loop.
        """
        if not self.session:
            raise ValueError("Not connected to MCP server")
            
        if tool_name not in self.available_tools:
            raise ValueError(f"Tool '{tool_name}' not found in available tools")
            
        try:
            enhanced_arguments = arguments.copy()

            if session_context:
                enhanced_arguments['auth_token'] = session_context.get('jwt_token')

            logger.debug(f"Executing tool '{tool_name}' with arguments: {enhanced_arguments}")

            # Execute the tool
            result = await self.session.call_tool(tool_name, enhanced_arguments)
            
            # Process result based on content type
            if result.content:
                # Handle different content types
                content_items = []
                for item in result.content:
                    if hasattr(item, 'text'):
                        content_items.append(item.text)
                    elif hasattr(item, 'type') and item.type == 'text':
                        content_items.append(item.text)
                    else:
                        content_items.append(str(item))
                        
                return "\n".join(content_items)
            
            return "Tool executed successfully (no output)"
            
        except Exception as e:
            logger.error(f"Failed to execute tool '{tool_name}': {str(e)}")
            raise RuntimeError(f"Tool execution failed: {str(e)}")
    
    async def get_resource(self, resource_uri: str) -> str:
        """Retrieve content from an MCP resource.
        
        Fetches the content of a specific MCP resource by its URI.
        
        Args:
            resource_uri: URI of the resource to retrieve
            
        Returns:
            str: Resource content as text
            
        Raises:
            ValueError: If not connected or resource not found
            RuntimeError: If resource retrieval fails
        """
        if not self.session:
            raise ValueError("Not connected to MCP server")
            
        if resource_uri not in self.available_resources:
            raise ValueError(f"Resource '{resource_uri}' not found")
            
        try:
            # Read the resource
            result = await self.session.read_resource(resource_uri)
            
            # Process content
            if result.contents:
                content_items = []
                for item in result.contents:
                    if hasattr(item, 'text'):
                        content_items.append(item.text)
                    elif hasattr(item, 'uri'):
                        # Handle embedded resources
                        content_items.append(f"[Resource: {item.uri}]")
                    else:
                        content_items.append(str(item))
                        
                return "\n".join(content_items)
                
            return "Resource is empty"
            
        except Exception as e:
            logger.error(f"Failed to get resource '{resource_uri}': {str(e)}")
            raise RuntimeError(f"Resource retrieval failed: {str(e)}")
    
    async def get_prompt(self, prompt_name: str, arguments: Optional[Dict[str, Any]] = None) -> str:
        """Get a formatted prompt from the MCP server.
        
        Retrieves and formats a prompt template from the MCP server.
        
        Args:
            prompt_name: Name of the prompt to retrieve
            arguments: Optional arguments for prompt formatting
            
        Returns:
            str: Formatted prompt text
            
        Raises:
            ValueError: If not connected or prompt not found
            RuntimeError: If prompt retrieval fails
        """
        if not self.session:
            raise ValueError("Not connected to MCP server")
            
        if prompt_name not in self.available_prompts:
            raise ValueError(f"Prompt '{prompt_name}' not found")
            
        try:
            # Get the prompt
            result = await self.session.get_prompt(prompt_name, arguments or {})
            
            # Process messages
            if result.messages:
                prompt_parts = []
                for message in result.messages:
                    role = message.role
                    content = message.content
                    
                    if isinstance(content, str):
                        prompt_parts.append(f"[{role}]: {content}")
                    elif isinstance(content, list):
                        # Handle multi-part content
                        content_text = " ".join(
                            item.text if hasattr(item, 'text') else str(item)
                            for item in content
                        )
                        prompt_parts.append(f"[{role}]: {content_text}")
                        
                return "\n".join(prompt_parts)
                
            return "Prompt has no content"
            
        except Exception as e:
            logger.error(f"Failed to get prompt '{prompt_name}': {str(e)}")
            raise RuntimeError(f"Prompt retrieval failed: {str(e)}")
    
    async def cleanup(self) -> None:
        """Clean up MCP connections and resources.
        
        Properly closes all connections and releases resources.
        Should be called when shutting down or switching servers.
        """
        try:
            await self.exit_stack.aclose()
            self.session = None
            self.available_tools.clear()
            self.available_resources.clear()
            self.available_prompts.clear()
            self._connected = False
            
            # Stop the event loop if running
            if self.loop and self.loop.is_running():
                self.loop.call_soon_threadsafe(self.loop.stop)
                if self.loop_thread and self.loop_thread.is_alive():
                    self.loop_thread.join(timeout=2)
            
            logger.info("MCP integration cleaned up")
        except Exception as e:
            logger.error(f"Error during MCP cleanup: {str(e)}")
    
    @property
    def is_connected(self) -> bool:
        """Check if connected to an MCP server.
        
        Returns:
            bool: True if connected, False otherwise
        """
        return self._connected
    
    def get_capabilities_summary(self) -> Dict[str, Any]:
        """Get a summary of available MCP capabilities.
        
        Returns:
            Dict: Summary of tools, resources, and prompts
        """
        return {
            "connected": self._connected,
            "transport": self.transport_type,
            "tools": list(self.available_tools.keys()),
            "resources": list(self.available_resources.keys()),
            "prompts": list(self.available_prompts.keys()),
            "tool_count": len(self.available_tools),
            "resource_count": len(self.available_resources),
            "prompt_count": len(self.available_prompts)
        }