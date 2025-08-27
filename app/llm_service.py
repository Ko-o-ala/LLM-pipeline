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
from typing import Optional, List, Dict, Any, AsyncGenerator
import boto3
from botocore.exceptions import ClientError
from flask import current_app
from dotenv import load_dotenv
from app.mcp_service import get_mcp_service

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
    
    def __init__(self) -> None:
        """Initialize LLM service with AWS Bedrock clients.
        
        Attempts to initialize AWS Bedrock clients using credentials from
        Flask configuration or environment variables.
        """
        self.bedrock_client: Optional[boto3.session.Session.client] = None
        self.bedrock_runtime: Optional[boto3.session.Session.client] = None
        self._init_bedrock()
        self.mcp_service = get_mcp_service()
        self.use_mcp = os.getenv('USE_MCP', 'true').lower() == 'true'
    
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

    def generate_response_sync(
        self,
        prompt: str,
        conversation_history: Optional[List[Dict[str, str]]] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        system_prompt: Optional[str] = None,
        session_data: Optional[Dict] = None
    ) -> Optional[str]:
        """Generate a response synchronously using Claude.

        This method is designed for compatibility with eventlet's threading model.
        It makes a blocking call to AWS Bedrock and returns the complete response.

        The method formats the conversation history and prompt according to Claude's
        message format, sends the request, and extracts the text response.

        Args:
            prompt: The user's input text to respond to
            conversation_history: List of previous conversation turns, each containing
                                'user' and 'assistant' keys
            max_tokens: Maximum tokens in response (default: from config)
            temperature: Creativity of response, 0.0-1.0 (default: from config)
            system_prompt: System instructions for the model (default: voice assistant prompt)

        Returns:
            Optional[str]: Generated response text, or None if generation fails

        Note:
            This method reinitializes the Bedrock client if needed, ensuring
            resilience to temporary connection issues.
        """
        if not self.bedrock_runtime:
            self._init_bedrock()
            if not self.bedrock_runtime:
                logger.error("Bedrock runtime not initialized")
                return None

        try:
            # Get configuration with Flask config priority over environment variables
            model_id: str = (current_app.config.get('BEDROCK_MODEL_ID') if current_app else None) or \
                          os.getenv('BEDROCK_MODEL_ID', 'us.anthropic.claude-sonnet-4-20250514-v1:0')
            max_tokens = max_tokens or \
                        (current_app.config.get('BEDROCK_MAX_TOKENS') if current_app else None) or \
                        int(os.getenv('BEDROCK_MAX_TOKENS', '1024'))
            temperature = temperature or \
                         (current_app.config.get('BEDROCK_TEMPERATURE') if current_app else None) or \
                         float(os.getenv('BEDROCK_TEMPERATURE', '0.7'))

            # Prepare messages
            messages = self._prepare_messages(prompt, conversation_history)

            # Enhance prompt with MCP context if enabled
            mcp_context = ""
            if self.use_mcp and session_data:
                try:
                    # Check if there's already an event loop running
                    try:
                        loop = asyncio.get_running_loop()
                        # If we're here, there's already a loop - we're in async context
                        # This shouldn't happen in sync function, so skip MCP
                        logger.debug("Event loop already running in sync context, skipping MCP")
                        mcp_context = ""
                    except RuntimeError:
                        # No event loop running, create a new one
                        loop = asyncio.new_event_loop()
                        asyncio.set_event_loop(loop)
                        try:
                            _, mcp_context = loop.run_until_complete(
                                self._enhance_with_mcp_context(prompt, session_data)
                            )
                        finally:
                            loop.close()
                except Exception as e:
                    logger.warning(f"MCP context enhancement failed: {str(e)}")

            # Prepare system prompt
            if not system_prompt:
                system_prompt = self._get_default_system_prompt()

            # Add MCP context to system prompt
            if mcp_context:
                system_prompt = f"{system_prompt}\n\n{mcp_context}"

            # Prepare request body for Claude
            request_body = {
                "anthropic_version": "bedrock-2023-05-31",
                "max_tokens": max_tokens,
                "temperature": temperature,
                "system": system_prompt,
                "messages": messages
            }

            # Make synchronous request
            response = self.bedrock_runtime.invoke_model(
                modelId=model_id,
                contentType="application/json",
                accept="application/json",
                body=json.dumps(request_body)
            )

            # Parse response
            response_body = json.loads(response['body'].read())

            # Extract text from Claude response
            if 'content' in response_body and response_body['content']:
                response_text = response_body['content'][0]['text']
                logger.info(f"Generated response: {response_text[:50]}...")
                return response_text
            else:
                logger.error(f"No content in response, response body: {response_body}")
                return None

        except ClientError as e:
            error_code = e.response['Error']['Code']
            error_message = e.response['Error']['Message']
            logger.error(f"Bedrock API error ({error_code}): {error_message}")
            return None

        except Exception as e:
            logger.error(f"Failed to generate response: {str(e)}")
            return None

    async def generate_response(
        self,
        prompt: str,
        conversation_history: Optional[List[Dict[str, str]]] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        system_prompt: Optional[str] = None,
        session_data: Optional[Dict] = None
    ) -> Optional[str]:
        """Generate a response asynchronously using Claude.

        Async wrapper around the synchronous Bedrock API using run_in_executor.
        This allows the method to be used in async contexts without blocking
        the event loop.

        The method follows the same process as generate_response_sync but runs
        in a thread pool executor for non-blocking operation.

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
            For true streaming, use generate_response_stream instead.
        """
        if not self.bedrock_runtime:
            self._init_bedrock()
            if not self.bedrock_runtime:
                logger.error("Bedrock runtime not initialized")
                return None

        try:
            # Get configuration with Flask config priority over environment variables
            model_id: str = (current_app.config.get('BEDROCK_MODEL_ID') if current_app else None) or \
                          os.getenv('BEDROCK_MODEL_ID', 'us.anthropic.claude-sonnet-4-20250514-v1:0')
            max_tokens = max_tokens or \
                        (current_app.config.get('BEDROCK_MAX_TOKENS') if current_app else None) or \
                        int(os.getenv('BEDROCK_MAX_TOKENS', '1024'))
            temperature = temperature or \
                         (current_app.config.get('BEDROCK_TEMPERATURE') if current_app else None) or \
                         float(os.getenv('BEDROCK_TEMPERATURE', '0.7'))

            # Prepare messages
            messages = self._prepare_messages(prompt, conversation_history)

            # Enhance prompt with MCP context if enabled (async version can just await)
            mcp_context = ""
            if self.use_mcp and session_data:
                _, mcp_context = await self._enhance_with_mcp_context(prompt, session_data)

            # Prepare system prompt
            if not system_prompt:
                system_prompt = self._get_default_system_prompt()

            # Add MCP context to system prompt
            if mcp_context:
                system_prompt = f"{system_prompt}\n\n{mcp_context}"

            # Prepare request body for Claude
            request_body = {
                "anthropic_version": "bedrock-2023-05-31",
                "max_tokens": max_tokens,
                "temperature": temperature,
                "system": system_prompt,
                "messages": messages
            }

            # Make request
            loop = asyncio.get_event_loop()
            response = await loop.run_in_executor(
                None,
                lambda: self.bedrock_runtime.invoke_model(
                    modelId=model_id,
                    contentType="application/json",
                    accept="application/json",
                    body=json.dumps(request_body)
                )
            )

            # Parse response
            response_body = json.loads(response['body'].read())

            # Extract text from Claude response
            if 'content' in response_body and response_body['content']:
                response_text = response_body['content'][0]['text']
                logger.info(f"Generated response: {response_text[:50]}...")
                return response_text
            else:
                logger.error("No content in response")
                return None

        except ClientError as e:
            error_code = e.response['Error']['Code']
            error_message = e.response['Error']['Message']
            logger.error(f"Bedrock API error ({error_code}): {error_message}")
            return None

        except Exception as e:
            logger.error(f"Failed to generate response: {str(e)}")
            return None
    
    async def generate_response_stream(
        self,
        prompt: str,
        conversation_history: Optional[List[Dict[str, str]]] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        system_prompt: Optional[str] = None,
        session_data: Optional[Dict] = None
    ) -> AsyncGenerator[str, None]:
        """Stream response generation for lower latency.
        
        Uses AWS Bedrock's streaming API to receive the response in chunks
        as it's generated. This reduces perceived latency as the user can
        see the response being typed out in real-time.
        
        The streaming response follows the Server-Sent Events format with
        different event types. This method filters for text deltas and
        yields them as they arrive.
        
        Args:
            prompt: The user's input text to respond to
            conversation_history: List of previous conversation turns
            max_tokens: Maximum tokens in response (default: from config)
            temperature: Creativity of response, 0.0-1.0 (default: from config)
            system_prompt: System instructions for the model
        
        Yields:
            str: Text chunks as they are generated by the model
            
        Note:
            The streaming API may have higher latency for the first token
            but provides better user experience for longer responses.
        """
        if not self.bedrock_runtime:
            self._init_bedrock()
            if not self.bedrock_runtime:
                logger.error("Bedrock runtime not initialized")
                return
        
        try:
            # Get configuration with Flask config priority over environment variables
            model_id: str = (current_app.config.get('BEDROCK_MODEL_ID') if current_app else None) or \
                          os.getenv('BEDROCK_MODEL_ID', 'us.anthropic.claude-sonnet-4-20250514-v1:0')
            max_tokens = max_tokens or \
                        (current_app.config.get('BEDROCK_MAX_TOKENS') if current_app else None) or \
                        int(os.getenv('BEDROCK_MAX_TOKENS', '1024'))
            temperature = temperature or \
                         (current_app.config.get('BEDROCK_TEMPERATURE') if current_app else None) or \
                         float(os.getenv('BEDROCK_TEMPERATURE', '0.7'))
            
            # Prepare messages
            messages = self._prepare_messages(prompt, conversation_history)
            
            # Enhance prompt with MCP context if enabled
            mcp_context = ""
            if self.use_mcp and session_data:
                _, mcp_context = await self._enhance_with_mcp_context(prompt, session_data)
            
            # Prepare system prompt
            if not system_prompt:
                system_prompt = self._get_default_system_prompt()
            
            # Add MCP context to system prompt
            if mcp_context:
                system_prompt = f"{system_prompt}\n\n{mcp_context}"
            
            # Prepare request body
            request_body = {
                "anthropic_version": "bedrock-2023-05-31",
                "max_tokens": max_tokens,
                "temperature": temperature,
                "system": system_prompt,
                "messages": messages
            }
            
            # Make streaming request
            loop = asyncio.get_event_loop()
            response = await loop.run_in_executor(
                None,
                lambda: self.bedrock_runtime.invoke_model_with_response_stream(
                    modelId=model_id,
                    contentType="application/json",
                    accept="application/json",
                    body=json.dumps(request_body)
                )
            )
            
            # Process streaming response
            stream = response.get('body')
            if stream:
                for event in stream:
                    chunk = event.get('chunk')
                    if chunk:
                        # Decode the chunk data
                        chunk_data = json.loads(chunk.get('bytes').decode())
                        
                        # Claude sends different event types during streaming:
                        # - message_start: Initial metadata
                        # - content_block_start: Beginning of content
                        # - content_block_delta: Actual text chunks
                        # - content_block_stop: End of content
                        # - message_delta: Usage statistics
                        # - message_stop: End of message
                        
                        # We only care about text deltas
                        if chunk_data.get('type') == 'content_block_delta':
                            delta = chunk_data.get('delta', {})
                            if delta.get('type') == 'text_delta':
                                text = delta.get('text', '')
                                if text:
                                    yield text
                                    
        except ClientError as e:
            error_code = e.response['Error']['Code']
            error_message = e.response['Error']['Message']
            logger.error(f"Bedrock streaming error ({error_code}): {error_message}")
            
        except Exception as e:
            logger.error(f"Failed to stream response: {str(e)}")
    
    def _prepare_messages(self, prompt: str, conversation_history: Optional[List[Dict[str, str]]]) -> List[Dict[str, Any]]:
        """Prepare messages in Claude's expected format.
        
        Converts conversation history and current prompt into the message
        format expected by Claude's API. The format requires alternating
        user and assistant messages.
        
        Args:
            prompt: Current user input
            conversation_history: Previous conversation turns
            
        Returns:
            List[Dict[str, Any]]: Messages formatted for Claude API
            
        Note:
            Limits history to last 10 turns to prevent context overflow
        """
        messages: List[Dict[str, Any]] = []
        
        # Add conversation history
        if conversation_history:
            for turn in conversation_history[-10:]:  # Limit to last 10 turns
                if 'user' in turn:
                    messages.append({
                        "role": "user",
                        "content": turn['user']
                    })
                if 'assistant' in turn:
                    messages.append({
                        "role": "assistant",
                        "content": turn['assistant']
                    })
        
        # Add current prompt
        messages.append({
            "role": "user",
            "content": prompt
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

    async def _enhance_with_mcp_context(self, prompt: str, session_data: Optional[Dict]) -> tuple[str, str]:
        """Enhance prompt with MCP context from KoOala API.
        
        This method implements the Model Context Protocol (MCP) by:
        1. Initializing the MCP service with user credentials
        2. Fetching relevant user context from the KoOala API
        3. Formatting the context for inclusion in the LLM prompt
        
        MCP provides a standardized way to inject external context into AI models,
        enabling more personalized and context-aware responses.
        
        Args:
            prompt: The user's input prompt
            session_data: Session data containing JWT token and user info
            
        Returns:
            Tuple of (enhanced_prompt, mcp_context_string)
            - enhanced_prompt: Original prompt (unchanged)
            - mcp_context_string: Formatted context to add to system prompt
        """
        if not session_data:
            logger.debug("No session data provided for MCP context")
            return prompt, ""
        
        try:
            # Initialize MCP service with JWT token if available
            jwt_token = session_data.get('jwt_token')
            if not jwt_token:
                logger.debug("No JWT token in session data for MCP")
                return prompt, ""
            
            # Initialize MCP service if not already done
            if not self.mcp_service.initialized:
                success = await self.mcp_service.initialize(session_data)
                if not success:
                    logger.warning("Failed to initialize MCP service")
                    return prompt, ""
            
            # Determine context type based on prompt content
            context_type = self._determine_context_type(prompt)
            
            # Get relevant context from MCP service
            context = await self.mcp_service.get_context_for_prompt(prompt, context_type)
            
            # Format context for LLM
            if context:
                mcp_context = self.mcp_service.format_context_for_llm(context)
                if mcp_context:
                    logger.info(f"Successfully enhanced prompt with MCP context (type: {context_type})")
                    return prompt, mcp_context
            
            logger.debug("No MCP context retrieved")
            return prompt, ""
            
        except Exception as e:
            logger.error(f"Error enhancing prompt with MCP context: {str(e)}")
            return prompt, ""
    
    def _determine_context_type(self, prompt: str) -> str:
        """Determine what type of context to fetch based on the prompt.
        
        Analyzes the user's prompt to determine the most relevant context type:
        - 'full': For general conversation needing comprehensive context
        - 'preferences': For questions about sleep, sounds, or preferences
        - 'minimal': For simple queries needing minimal context
        
        Args:
            prompt: The user's input prompt
            
        Returns:
            str: Context type ('full', 'preferences', or 'minimal')
        """
        import re
        prompt_lower = prompt.lower()
        
        # Keywords that suggest needing preference context
        preference_keywords = [
            'sleep', 'sound', 'relax', 'prefer', 'like', 'favorite',
            'recommend', 'suggest', 'help me', 'what should', 'meditation',
            'noise', 'music', 'calm', 'anxiety', 'stress'
        ]
        
        # Keywords that suggest needing minimal context
        # Use word boundaries for short words to avoid false matches
        minimal_keywords = [
            'what time', 'how are', 'hello', r'\bhi\b', 'thanks', r'\bbye\b',
            'weather', 'date', r'\bday\b', r'\btime\b'
        ]
        
        # Check for preference-related queries
        if any(keyword in prompt_lower for keyword in preference_keywords):
            return 'preferences'
        
        # Check for simple queries (with word boundary checking for short words)
        for keyword in minimal_keywords:
            if keyword.startswith(r'\b') and keyword.endswith(r'\b'):
                # Use regex for word boundary checking
                if re.search(keyword, prompt_lower):
                    return 'minimal'
            else:
                # Use simple substring matching for phrases
                if keyword in prompt_lower:
                    return 'minimal'
        
        # Default to full context for general conversation
        return 'full'
