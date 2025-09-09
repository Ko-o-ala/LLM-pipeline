"""AWS Bedrock Claude integration for language model responses.

This module provides integration with AWS Bedrock to use Claude language models
for generating conversational responses. It supports both synchronous and
asynchronous operations, including streaming for reduced latency.

Key Features:
1. AWS Bedrock Integration: Uses boto3 for AWS API calls
2. Multiple Response Modes: Sync, async, and streaming
3. Conversation Context: Maintains conversation history
4. Error Handling: Graceful fallback on AWS errors
5. Configuration: Flexible config via Flask or environment

Architecture:
- Uses Claude models via AWS Bedrock runtime API
- Supports both invoke_model and invoke_model_with_response_stream
- Handles authentication via AWS credentials
- Configurable model parameters (temperature, max_tokens)

Configuration:
    AWS_ACCESS_KEY_ID: AWS access key for authentication
    AWS_SECRET_ACCESS_KEY: AWS secret key
    LLM_AWS_REGION: AWS region for Bedrock (default: us-east-1)
    BEDROCK_MODEL_ID: Claude model identifier
    BEDROCK_MAX_TOKENS: Maximum response tokens
    BEDROCK_TEMPERATURE: Response creativity (0.0-1.0)

Models:
    The service uses Claude models available through AWS Bedrock.
    Default: anthropic.claude-sonnet-4-20250514-v1:0
"""

import json
import logging
import asyncio
import os
from typing import Optional, List, Dict, Any, Tuple
import boto3
from botocore.exceptions import ClientError
from flask import current_app
from dotenv import load_dotenv
from app.mcp_integration import MCPIntegration

# Load environment variables
load_dotenv()

logger = logging.getLogger(__name__)

class LLMService:
    """Service for generating language model responses using AWS Bedrock Claude.
    
    This service provides a unified interface for interacting with Claude models
    through AWS Bedrock. It handles:
    - AWS authentication and client initialization
    - Request formatting for Claude API
    - Response parsing and error handling
    - Both synchronous and streaming responses
    
    The service automatically initializes AWS clients on first use and provides
    fallback to environment variables if Flask config is unavailable.
    
    Attributes:
        bedrock_client: AWS Bedrock client for model information
        bedrock_runtime: AWS Bedrock runtime client for inference
    """
    
    def __init__(self, use_mcp: bool = None) -> None:
        """Initialize LLM service with AWS Bedrock clients.
        
        Attempts to initialize AWS Bedrock clients using credentials from
        Flask configuration or environment variables.
        
        Args:
            use_mcp: Enable MCP integration (default: from config/env)
        """
        self.bedrock_client: Optional[boto3.session.Session.client] = None
        self.bedrock_runtime: Optional[boto3.session.Session.client] = None
        self.mcp_integration: Optional[MCPIntegration] = None
        
        # Determine if MCP should be used
        if use_mcp is None:
            use_mcp = self._get_config_value('MCP_ENABLED', 'false').lower() == 'true'
        self.use_mcp = use_mcp
        
        self._init_bedrock()
        
        # Initialize MCP if enabled
        if self.use_mcp:
            self.mcp_integration = MCPIntegration()
    
    def _init_bedrock(self) -> None:
        """Initialize AWS Bedrock clients for model access.
        
        Attempts to configure AWS Bedrock clients using credentials from:
        1. Flask application configuration (if available)
        2. Environment variables (fallback)
        
        The method initializes two clients:
        - bedrock_runtime: For model inference (invoke_model)
        - bedrock_client: For model information (list_models, etc.)
        
        If initialization fails, the service remains functional but returns
        None for all generation requests.
        """
        try:
            # Get AWS credentials from config or environment
            aws_access_key: Optional[str] = None
            aws_secret_key: Optional[str] = None
            aws_region: str = 'ap-northeast-2'
            llm_aws_region: str = 'us-east-1'
            
            if current_app:
                aws_access_key = current_app.config.get('AWS_ACCESS_KEY_ID')
                aws_secret_key = current_app.config.get('AWS_SECRET_ACCESS_KEY')
                aws_region = current_app.config.get('AWS_REGION', 'ap-northeast-2')
                llm_aws_region = current_app.config.get('LLM_AWS_REGION', 'us-east-1')
            
            # Fallback to direct environment variable access
            if not aws_access_key:
                aws_access_key = os.getenv('AWS_ACCESS_KEY_ID')
            if not aws_secret_key:
                aws_secret_key = os.getenv('AWS_SECRET_ACCESS_KEY')
            if not aws_region:
                aws_region = os.getenv('AWS_REGION', 'ap-northeast-2')
            if not llm_aws_region:
                llm_aws_region = os.getenv('LLM_AWS_REGION', 'us-east-1')
            
            if aws_access_key and aws_secret_key:
                # Create Bedrock runtime client
                self.bedrock_runtime = boto3.client(
                    service_name='bedrock-runtime',
                    region_name=llm_aws_region
                )
                
                # Create Bedrock client for model info
                self.bedrock_client = boto3.client(
                    service_name='bedrock',
                    region_name=llm_aws_region
                )
                
                logger.info(f"AWS Bedrock client initialized for region: {llm_aws_region}")
            else:
                logger.warning("AWS credentials not found")
                
        except Exception as e:
            logger.error(f"Failed to initialize Bedrock client: {str(e)}")
            self.bedrock_runtime = None
            self.bedrock_client = None
    
    def _get_config_value(self, key: str, default: str = None) -> Optional[str]:
        """Get configuration value from Flask config or environment.
        
        Args:
            key: Configuration key to retrieve
            default: Default value if not found
            
        Returns:
            Optional[str]: Configuration value or default
        """
        if current_app:
            value = current_app.config.get(key)
            if value is not None:
                return value
        return os.getenv(key, default)

    async def add_mcp_server(self, server_config: Dict[str, Any]) -> None:
        """Initialize MCP integration with server configuration.
        
        This method intelligently handles being called from different event loop contexts.
        If called from a temporary event loop (like during initialization), it uses
        the sync version to ensure the connection happens in the MCP's persistent loop.
        
        Args:
            server_config: Configuration for MCP server connection
                - type: 'stdio' or 'sse'
                - path: Path to server script (for stdio)
                - url: Server URL (for sse)
                - args: Optional arguments (for stdio)
                - env: Optional environment variables (for stdio)
                - headers: Optional headers (for sse)
        """
        if not self.use_mcp or not self.mcp_integration:
            logger.warning("MCP is not enabled")
            return
            
        server_type = server_config.get('type', 'stdio')
        
        try:
            # Always use sync version to ensure connection in persistent loop
            # This avoids issues with temporary event loops during initialization
            logger.debug("Using sync connection method for MCP server to ensure persistent event loop")
            
            if server_type == 'stdio':
                self.mcp_integration.connect_to_stdio_server_sync(
                    server_config['path'],
                    args=server_config.get('args'),
                    env=server_config.get('env')
                )
            elif server_type == 'sse':
                # For now, SSE still uses async - add sync version if needed
                logger.warning("SSE connection using async method - may have event loop issues")
                await self.mcp_integration.connect_to_sse_server(
                    server_config['url'],
                    headers=server_config.get('headers')
                )
            else:
                raise ValueError(f"Unsupported MCP server type: {server_type}")
                
            logger.info(f"MCP initialized with {server_type} server")
            
        except Exception as e:
            logger.error(f"Failed to initialize MCP: {str(e)}", exc_info=True)
            self.use_mcp = False


    async def generate_response(
        self,
        prompt: str,
        conversation_history: Optional[List[Dict[str, str]]] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        system_prompt: Optional[str] = None,
        session_data: Optional[Dict] = None,
        max_iterations: int = 100
    ) -> Optional[str]:
        """Generate response with MCP tool support via Bedrock Converse API.

        Uses AWS Bedrock's Converse API with tool calling capabilities to
        integrate MCP tools into the response generation process.

        Args:
            prompt: The user's input text to respond to
            conversation_history: List of previous conversation turns
            max_tokens: Maximum tokens in response (default: from config)
            temperature: Creativity of response, 0.0-1.0 (default: from config)
            system_prompt: System instructions for the model

        Returns:
            Optional[str]: Generated response text, or None if generation fails

        Note:
            While this method is async, the underlying Bedrock API is synchronous.
            Both MCP and non-MCP responses use the invoke API for consistency.
        """
        try:
            # Get configuration
            model_id = self._get_config_value('BEDROCK_MODEL_ID', 'us.anthropic.claude-sonnet-4-20250514-v1:0')
            max_tokens = max_tokens or int(self._get_config_value('BEDROCK_MAX_TOKENS', '1024'))
            temperature = temperature or float(self._get_config_value('BEDROCK_TEMPERATURE', '0.7'))

            # Prepare messages for Converse API
            messages = self._prepare_converse_messages(prompt, conversation_history)

            # Prepare system prompt
            if not system_prompt:
                system_prompt = self._get_default_system_prompt()

            # Build request parameters
            request_params = {
                "modelId": model_id,
                "messages": messages,
                "inferenceConfig": {
                    "maxTokens": max_tokens,
                    "temperature": temperature
                },
                "system": [{"text": system_prompt}]
            }

            # Build tools list
            tools = []
            
            # Add custom disconnect tool for sleep detection
            disconnect_tool = {
                "toolSpec": {
                    "name": "disconnect_for_sleep",
                    "description": "Disconnect the session when the user indicates they want to sleep or go to bed. Use this when the user says things like '나 졸려', '나 이제 잘래', '잘게', 'I'm sleepy', 'I want to sleep', 'good night', etc.",
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "reason": {
                                    "type": "string",
                                    "description": "The user's statement that indicated sleep intent"
                                }
                            },
                            "required": ["reason"]
                        }
                    }
                }
            }
            tools.append(disconnect_tool)
            
            # Add MCP tools if available
            if self.use_mcp and self.mcp_integration and self.mcp_integration.is_connected:
                mcp_tools = self.mcp_integration.convert_tools_to_bedrock_format()
                if mcp_tools:
                    tools.extend(mcp_tools)
                    logger.debug(f"Added {len(mcp_tools)} MCP tools to request")
            
            # Add tools to request if any are available
            if tools:
                request_params["toolConfig"] = {
                    "tools": tools,
                    "toolChoice": {"auto": {}}
                }
                logger.debug(f"Added {len(tools)} total tools to request")

            response = None

            # Check if tools were used and process them if needed
            for iteration in range(max_iterations):
                logger.info(f"Converse API call, iteration {iteration + 1}")
                logger.debug(f"Converse request params: {json.dumps(request_params)}")

                response = self.bedrock_runtime.converse(**request_params)

                logger.debug(f"Converse response: {json.dumps(response)}")

                # Get the output message
                output_message = response.get("output", {}).get("message", {})
                stop_reason = response.get("stopReason", "")

                # Append output message to conversation
                messages.append(output_message)

                tool_results: List[Dict[str, Any]] = []

                # Check if the model wants to use tools
                if stop_reason != "tool_use":
                    break

                tool_use = None

                for content in output_message["content"]:
                    if content.get("toolUse"):
                        tool_use = content
                        break

                tool_name = tool_use["toolUse"]["name"]
                tool_input = tool_use["toolUse"]["input"]
                tool_use_id = tool_use["toolUse"]["toolUseId"]

                logger.info(f"Executing tool \"{tool_name}\" with input: {tool_input}")

                try:
                    # Handle custom disconnect tool
                    if tool_name == "disconnect_for_sleep":
                        reason = tool_input.get("reason", "User indicated sleep intent")
                        logger.info(f"Sleep intent detected: {reason}")
                        
                        # Set flag in session data to trigger disconnect
                        if session_data:
                            session_data['trigger_disconnect'] = True
                            session_data['disconnect_reason'] = 'sound'
                            session_data['disconnect_message'] = reason
                        
                        # Return acknowledgment
                        result = "OK, I understand you want to sleep. Have a good rest!"
                        
                        tool_results.append({
                            "toolUseId": tool_use_id,
                            "content": [{"text": result}]
                        })
                    
                    # Execute MCP tools
                    elif self.mcp_integration:
                        result = await self.mcp_integration.execute_tool(tool_name, tool_input, session_data)

                        logger.info(f"Tool \"{tool_name}\" executed successfully")
                        logger.debug(f"Tool result: {result}")

                        tool_results.append({
                            "toolUseId": tool_use_id,
                            "content": [{"text": result}]
                        })
                    else:
                        raise ValueError(f"Unknown tool: {tool_name}")

                except Exception as e:
                    logger.error(f"Tool execution failed: {str(e)}")
                    tool_results.append({
                        "toolUseId": tool_use_id,
                        "content": [{"text": f"Tool execution failed: {str(e)}"}],
                        "status": "error"
                    })

                # Add tool results to conversation and make follow-up call
                for tool_result in tool_results:
                    messages.append({
                        "role": "user",
                        "content": [
                            {
                                "toolResult": tool_result
                            }
                        ]
                    })

                # Make follow-up call with tool results
                request_params["messages"] = messages

            # Extract final text response
            final_message = response.get("output", {}).get("message", {})
            if final_message.get("content"):
                for content in final_message["content"]:
                    if content.get("text"):
                        return content["text"]

            return None

        except ClientError as e:
            error_code = e.response['Error']['Code']
            error_message = e.response['Error']['Message']
            logger.error(f"Bedrock Converse API error ({error_code}): {error_message}")
            return None

        except Exception as e:
            logger.error(f"Failed to generate response with MCP: {str(e)}")
            return None

    def _prepare_converse_messages(self, prompt: str, conversation_history: Optional[List[Dict[str, str]]]) -> List[Dict[str, Any]]:
        """Prepare messages in Bedrock Converse API format.
        
        The Converse API has a slightly different message format than the
        standard invoke_model API.
        
        Args:
            prompt: Current user input
            conversation_history: Previous conversation turns
            
        Returns:
            List[Dict[str, Any]]: Messages formatted for Converse API
        """
        messages: List[Dict[str, Any]] = []
        
        # Add conversation history
        if conversation_history:
            for turn in conversation_history[-10:]:  # Limit to last 10 turns
                if 'user' in turn:
                    messages.append({
                        "role": "user",
                        "content": [{"text": turn['user']}]
                    })
                if 'assistant' in turn:
                    messages.append({
                        "role": "assistant",
                        "content": [{"text": turn['assistant']}]
                    })
        
        # Add current prompt
        messages.append({
            "role": "user",
            "content": [{"text": prompt}]
        })
        
        return messages

    def _get_default_system_prompt(self) -> str:
        """Get default system prompt optimized for voice interaction.
        
        Reads the system prompt from system_prompt.txt file in the project root.
        Falls back to a hardcoded prompt if the file cannot be read.
        
        Returns:
            str: System prompt for voice assistant behavior
        """
        try:
            # Get the project root directory (parent of app directory)
            current_dir = os.path.dirname(os.path.abspath(__file__))
            project_root = os.path.dirname(current_dir)
            prompt_file_path = os.path.join(project_root, 'system_prompt.txt')
            
            # Read system prompt from file
            with open(prompt_file_path, 'r', encoding='utf-8') as f:
                return f.read().strip()
        except Exception as e:
            logger.warning(f"Failed to read system prompt from file: {str(e)}")
            # Fallback to hardcoded prompt
            return """You are a helpful voice assistant. Your responses should be:
1. Conversational and natural, as if speaking
2. Concise but informative
3. Friendly and engaging
4. Appropriate for voice output (avoid complex formatting)
5. Contextually aware of the ongoing conversation

Remember that the user is speaking to you and will hear your response, so make it sound natural and conversational."""
    
    async def cleanup(self) -> None:
        """Clean up resources including MCP connections."""
        if self.mcp_integration:
            await self.mcp_integration.cleanup()
            self.mcp_integration = None
    
    def get_mcp_status(self) -> Dict[str, Any]:
        """Get current MCP integration status.
        
        Returns:
            Dict: MCP status and capabilities
        """
        if not self.use_mcp or not self.mcp_integration:
            return {"enabled": False, "reason": "MCP not enabled"}
        
        if not self.mcp_integration.is_connected:
            return {"enabled": True, "connected": False}
        
        return {
            "enabled": True,
            "connected": True,
            "capabilities": self.mcp_integration.get_capabilities_summary()
        }

