"""
Unit tests for LLM service (AWS Bedrock Claude integration).

Tests Claude model invocation, streaming responses, conversation context,
message formatting, and error handling.
"""
import pytest
import json
import asyncio
from unittest.mock import Mock, patch, AsyncMock, MagicMock
from botocore.exceptions import ClientError, BotoCoreError

from app.llm_service import LLMService


class TestLLMService:
    """Test LLMService class functionality."""
    
    def test_init_default_values(self):
        """Test LLMService initialization with default values."""
        service = LLMService()
        
        assert service.region == 'ap-northeast-2'
        assert service.model_id == 'anthropic.claude-sonnet-4-20250514-v1:0'
        assert service.max_tokens == 1024
        assert service.temperature == 0.7
        assert service.client is not None
    
    def test_init_custom_values(self):
        """Test LLMService initialization with custom values."""
        service = LLMService(
            region='us-west-2',
            model_id='anthropic.claude-3-haiku-20240307-v1:0',
            max_tokens=2048,
            temperature=0.5
        )
        
        assert service.region == 'us-west-2'
        assert service.model_id == 'anthropic.claude-3-haiku-20240307-v1:0'
        assert service.max_tokens == 2048
        assert service.temperature == 0.5
    
    @patch('app.llm_service.boto3.client')
    def test_client_initialization(self, mock_boto_client):
        """Test Bedrock client initialization."""
        mock_client = Mock()
        mock_boto_client.return_value = mock_client
        
        service = LLMService(region='us-east-1')
        
        mock_boto_client.assert_called_once_with(
            'bedrock-runtime',
            region_name='us-east-1'
        )
        assert service.client == mock_client
    
    def test_format_messages_empty_history(self):
        """Test message formatting with empty conversation history."""
        service = LLMService()
        messages = service._format_messages([], "Current user message")
        
        expected = [
            {
                "role": "user",
                "content": "Current user message"
            }
        ]
        assert messages == expected
    
    def test_format_messages_with_history(self, conversation_history):
        """Test message formatting with conversation history."""
        service = LLMService()
        messages = service._format_messages(conversation_history, "New message")
        
        expected = [
            {
                "role": "user", 
                "content": "Hello"
            },
            {
                "role": "assistant",
                "content": "Hi there!"
            },
            {
                "role": "user",
                "content": "How are you?"
            },
            {
                "role": "assistant", 
                "content": "I am well!"
            },
            {
                "role": "user",
                "content": "New message"
            }
        ]
        assert messages == expected
    
    def test_format_messages_limit_history(self):
        """Test message formatting with history limit."""
        service = LLMService()
        
        # Create long conversation history (more than limit of 10)
        long_history = []
        for i in range(15):
            long_history.append({
                'timestamp': 1234567890.0 + i,
                'user': f'User message {i}',
                'assistant': f'Assistant response {i}'
            })
        
        messages = service._format_messages(long_history, "Final message")
        
        # Should only include last 10 conversation turns + current message
        # 10 turns = 20 messages (user + assistant) + 1 current = 21 total
        assert len(messages) == 21
        
        # First message should be from turn 5 (after limiting to last 10)
        assert messages[0]['content'] == "User message 5"
        assert messages[-1]['content'] == "Final message"
    
    def test_create_system_prompt_default(self):
        """Test system prompt creation with default settings."""
        service = LLMService()
        system_prompt = service._create_system_prompt()
        
        assert "voice assistant" in system_prompt.lower()
        assert "conversational" in system_prompt.lower()
        assert "concise" in system_prompt.lower()
        assert "natural" in system_prompt.lower()
    
    def test_create_system_prompt_custom(self):
        """Test system prompt creation with custom context."""
        service = LLMService()
        custom_context = "You are a medical assistant specialized in cardiology."
        system_prompt = service._create_system_prompt(custom_context)
        
        assert "medical assistant" in system_prompt
        assert "cardiology" in system_prompt
        assert "voice" in system_prompt.lower()  # Should still mention voice context
    
    @pytest.mark.asyncio
    async def test_generate_response_success(self, mock_bedrock_client):
        """Test successful response generation."""
        service = LLMService()
        service.client = mock_bedrock_client
        
        # Mock streaming response
        mock_response = {
            'body': Mock()
        }
        
        def mock_iter_events():
            # Simulate Claude streaming response
            yield {
                'chunk': {
                    'bytes': json.dumps({
                        'type': 'content_block_delta',
                        'delta': {'text': 'Hello '}
                    }).encode()
                }
            }
            yield {
                'chunk': {
                    'bytes': json.dumps({
                        'type': 'content_block_delta', 
                        'delta': {'text': 'there!'}
                    }).encode()
                }
            }
            yield {
                'chunk': {
                    'bytes': json.dumps({
                        'type': 'message_stop'
                    }).encode()
                }
            }
        
        mock_response['body'].iter_events.return_value = mock_iter_events()
        mock_bedrock_client.invoke_model_with_response_stream.return_value = mock_response
        
        result = await service.generate_response("Test message")
        
        assert result == "Hello there!"
        mock_bedrock_client.invoke_model_with_response_stream.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_generate_response_with_history(self, mock_bedrock_client, conversation_history):
        """Test response generation with conversation history."""
        service = LLMService()
        service.client = mock_bedrock_client
        
        # Mock response
        mock_response = {
            'body': Mock()
        }
        mock_response['body'].iter_events.return_value = [
            {
                'chunk': {
                    'bytes': json.dumps({
                        'type': 'content_block_delta',
                        'delta': {'text': 'Response with context'}
                    }).encode()
                }
            },
            {
                'chunk': {
                    'bytes': json.dumps({'type': 'message_stop'}).encode()
                }
            }
        ]
        mock_bedrock_client.invoke_model_with_response_stream.return_value = mock_response
        
        result = await service.generate_response(
            "New message", 
            conversation_history=conversation_history
        )
        
        assert result == "Response with context"
        
        # Verify request body includes conversation history
        call_args = mock_bedrock_client.invoke_model_with_response_stream.call_args
        request_body = json.loads(call_args[1]['body'])
        assert len(request_body['messages']) == 5  # 2 history turns + 1 new = 5 messages
    
    @pytest.mark.asyncio
    async def test_generate_response_streaming_callback(self, mock_bedrock_client):
        """Test response generation with streaming callback."""
        service = LLMService()
        service.client = mock_bedrock_client
        
        # Track callback calls
        callback_texts = []
        
        async def test_callback(text):
            callback_texts.append(text)
        
        # Mock streaming response
        mock_response = {
            'body': Mock()
        }
        mock_response['body'].iter_events.return_value = [
            {
                'chunk': {
                    'bytes': json.dumps({
                        'type': 'content_block_delta',
                        'delta': {'text': 'Chunk 1 '}
                    }).encode()
                }
            },
            {
                'chunk': {
                    'bytes': json.dumps({
                        'type': 'content_block_delta',
                        'delta': {'text': 'Chunk 2'}
                    }).encode()
                }
            },
            {
                'chunk': {
                    'bytes': json.dumps({'type': 'message_stop'}).encode()
                }
            }
        ]
        mock_bedrock_client.invoke_model_with_response_stream.return_value = mock_response
        
        result = await service.generate_response_streaming(
            "Test message",
            callback=test_callback
        )
        
        assert result == "Chunk 1 Chunk 2"
        assert callback_texts == ['Chunk 1 ', 'Chunk 2']
    
    @pytest.mark.asyncio
    async def test_generate_response_empty_message(self, mock_bedrock_client):
        """Test response generation with empty message."""
        service = LLMService()
        service.client = mock_bedrock_client
        
        result = await service.generate_response("")
        
        assert result is None
        mock_bedrock_client.invoke_model_with_response_stream.assert_not_called()
    
    @pytest.mark.asyncio
    async def test_generate_response_api_error(self, mock_bedrock_client):
        """Test response generation with API error."""
        service = LLMService()
        service.client = mock_bedrock_client
        
        # Mock API error
        error = ClientError(
            error_response={'Error': {'Code': 'ValidationException', 'Message': 'Invalid request'}},
            operation_name='InvokeModelWithResponseStream'
        )
        mock_bedrock_client.invoke_model_with_response_stream.side_effect = error
        
        result = await service.generate_response("Test message")
        
        assert result is None
    
    @pytest.mark.asyncio
    async def test_generate_response_malformed_json(self, mock_bedrock_client):
        """Test handling of malformed JSON in response."""
        service = LLMService()
        service.client = mock_bedrock_client
        
        # Mock response with malformed JSON
        mock_response = {
            'body': Mock()
        }
        mock_response['body'].iter_events.return_value = [
            {
                'chunk': {
                    'bytes': b'invalid json'
                }
            },
            {
                'chunk': {
                    'bytes': json.dumps({'type': 'message_stop'}).encode()
                }
            }
        ]
        mock_bedrock_client.invoke_model_with_response_stream.return_value = mock_response
        
        result = await service.generate_response("Test message")
        
        # Should handle gracefully and return empty string
        assert result == ""
    
    @pytest.mark.asyncio
    async def test_generate_response_unexpected_event_type(self, mock_bedrock_client):
        """Test handling of unexpected event types."""
        service = LLMService()
        service.client = mock_bedrock_client
        
        # Mock response with unexpected event types
        mock_response = {
            'body': Mock()
        }
        mock_response['body'].iter_events.return_value = [
            {
                'chunk': {
                    'bytes': json.dumps({
                        'type': 'unknown_event_type',
                        'data': {'some': 'data'}
                    }).encode()
                }
            },
            {
                'chunk': {
                    'bytes': json.dumps({
                        'type': 'content_block_delta',
                        'delta': {'text': 'Valid text'}
                    }).encode()
                }
            },
            {
                'chunk': {
                    'bytes': json.dumps({'type': 'message_stop'}).encode()
                }
            }
        ]
        mock_bedrock_client.invoke_model_with_response_stream.return_value = mock_response
        
        result = await service.generate_response("Test message")
        
        # Should ignore unknown events and process valid ones
        assert result == "Valid text"
    
    @pytest.mark.asyncio
    async def test_generate_response_callback_error(self, mock_bedrock_client):
        """Test handling of callback errors during streaming."""
        service = LLMService()
        service.client = mock_bedrock_client
        
        # Callback that raises an error
        async def error_callback(text):
            raise Exception("Callback error")
        
        # Mock streaming response
        mock_response = {
            'body': Mock()
        }
        mock_response['body'].iter_events.return_value = [
            {
                'chunk': {
                    'bytes': json.dumps({
                        'type': 'content_block_delta',
                        'delta': {'text': 'Test text'}
                    }).encode()
                }
            },
            {
                'chunk': {
                    'bytes': json.dumps({'type': 'message_stop'}).encode()
                }
            }
        ]
        mock_bedrock_client.invoke_model_with_response_stream.return_value = mock_response
        
        # Should not raise exception, just log error
        result = await service.generate_response_streaming(
            "Test message",
            callback=error_callback
        )
        
        assert result == "Test text"
    
    def test_create_request_body(self):
        """Test request body creation."""
        service = LLMService(max_tokens=512, temperature=0.8)
        
        messages = [
            {"role": "user", "content": "Test message"}
        ]
        
        body = service._create_request_body(messages)
        parsed_body = json.loads(body)
        
        assert parsed_body['anthropic_version'] == "bedrock-2023-05-31"
        assert parsed_body['max_tokens'] == 512
        assert parsed_body['temperature'] == 0.8
        assert parsed_body['messages'] == messages
        assert 'system' in parsed_body
        assert len(parsed_body['system']) > 0
    
    def test_create_request_body_with_system_context(self):
        """Test request body creation with custom system context."""
        service = LLMService()
        
        messages = [{"role": "user", "content": "Test"}]
        custom_context = "You are a helpful coding assistant."
        
        body = service._create_request_body(messages, system_context=custom_context)
        parsed_body = json.loads(body)
        
        assert custom_context in parsed_body['system']


class TestLLMServiceConfiguration:
    """Test service configuration and model parameters."""
    
    def test_model_id_variations(self):
        """Test different Claude model IDs."""
        model_ids = [
            'anthropic.claude-sonnet-4-20250514-v1:0',
            'anthropic.claude-3-haiku-20240307-v1:0',
            'anthropic.claude-3-opus-20240229-v1:0'
        ]
        
        for model_id in model_ids:
            service = LLMService(model_id=model_id)
            assert service.model_id == model_id
    
    def test_temperature_bounds(self):
        """Test temperature parameter bounds."""
        # Valid temperatures
        valid_temps = [0.0, 0.5, 1.0]
        for temp in valid_temps:
            service = LLMService(temperature=temp)
            assert service.temperature == temp
        
        # Test extreme values (should be allowed by service)
        service_low = LLMService(temperature=0.01)
        assert service_low.temperature == 0.01
        
        service_high = LLMService(temperature=0.99)
        assert service_high.temperature == 0.99
    
    def test_max_tokens_settings(self):
        """Test max tokens parameter."""
        token_limits = [256, 512, 1024, 2048, 4096]
        
        for limit in token_limits:
            service = LLMService(max_tokens=limit)
            assert service.max_tokens == limit
    
    def test_region_configuration(self):
        """Test AWS region configuration."""
        regions = [
            'us-east-1',
            'us-west-2', 
            'eu-west-1',
            'ap-northeast-1',
            'ap-southeast-1'
        ]
        
        for region in regions:
            service = LLMService(region=region)
            assert service.region == region


class TestLLMServiceErrorHandling:
    """Test error handling and edge cases."""
    
    @pytest.mark.asyncio
    async def test_network_timeout(self, mock_bedrock_client):
        """Test handling of network timeouts."""
        service = LLMService()
        service.client = mock_bedrock_client
        
        # Mock timeout error
        mock_bedrock_client.invoke_model_with_response_stream.side_effect = \
            BotoCoreError(error_msg="Request timeout")
        
        result = await service.generate_response("Test message")
        
        assert result is None
    
    @pytest.mark.asyncio
    async def test_insufficient_permissions(self, mock_bedrock_client):
        """Test handling of insufficient AWS permissions."""
        service = LLMService()
        service.client = mock_bedrock_client
        
        # Mock permission error
        error = ClientError(
            error_response={
                'Error': {
                    'Code': 'AccessDeniedException',
                    'Message': 'User is not authorized to perform: bedrock:InvokeModel'
                }
            },
            operation_name='InvokeModelWithResponseStream'
        )
        mock_bedrock_client.invoke_model_with_response_stream.side_effect = error
        
        result = await service.generate_response("Test message")
        
        assert result is None
    
    @pytest.mark.asyncio
    async def test_model_not_available(self, mock_bedrock_client):
        """Test handling of model not available error."""
        service = LLMService()
        service.client = mock_bedrock_client
        
        # Mock model not available error
        error = ClientError(
            error_response={
                'Error': {
                    'Code': 'ValidationException',
                    'Message': 'The requested model is not available in this region'
                }
            },
            operation_name='InvokeModelWithResponseStream'
        )
        mock_bedrock_client.invoke_model_with_response_stream.side_effect = error
        
        result = await service.generate_response("Test message")
        
        assert result is None
    
    @pytest.mark.asyncio
    async def test_request_too_large(self, mock_bedrock_client):
        """Test handling of request too large error."""
        service = LLMService()
        service.client = mock_bedrock_client
        
        # Mock request too large error
        error = ClientError(
            error_response={
                'Error': {
                    'Code': 'ValidationException',
                    'Message': 'Request payload is too large'
                }
            },
            operation_name='InvokeModelWithResponseStream'
        )
        mock_bedrock_client.invoke_model_with_response_stream.side_effect = error
        
        # Very long message
        long_message = "This is a very long message. " * 1000
        result = await service.generate_response(long_message)
        
        assert result is None
    
    @pytest.mark.asyncio
    async def test_rate_limiting(self, mock_bedrock_client):
        """Test handling of rate limiting."""
        service = LLMService()
        service.client = mock_bedrock_client
        
        # Mock rate limit error
        error = ClientError(
            error_response={
                'Error': {
                    'Code': 'ThrottlingException',
                    'Message': 'Rate exceeded'
                }
            },
            operation_name='InvokeModelWithResponseStream'
        )
        mock_bedrock_client.invoke_model_with_response_stream.side_effect = error
        
        result = await service.generate_response("Test message")
        
        assert result is None
    
    @pytest.mark.asyncio
    async def test_corrupted_response_stream(self, mock_bedrock_client):
        """Test handling of corrupted response stream."""
        service = LLMService()
        service.client = mock_bedrock_client
        
        # Mock response with corrupted stream
        mock_response = {
            'body': Mock()
        }
        
        def corrupted_stream():
            yield {'chunk': {'bytes': b'corrupted_data'}}
            # Simulate stream ending abruptly
            raise Exception("Stream corrupted")
        
        mock_response['body'].iter_events.return_value = corrupted_stream()
        mock_bedrock_client.invoke_model_with_response_stream.return_value = mock_response
        
        result = await service.generate_response("Test message")
        
        # Should handle gracefully
        assert result == ""
    
    def test_invalid_credentials(self):
        """Test handling of invalid AWS credentials."""
        # Invalid credentials should be handled by boto3/config validation
        service = LLMService()
        assert service.client is not None  # Client creation should still work
    
    @pytest.mark.asyncio
    async def test_extremely_long_conversation_history(self, mock_bedrock_client):
        """Test handling of extremely long conversation history."""
        service = LLMService()
        service.client = mock_bedrock_client
        
        # Create extremely long history
        long_history = []
        for i in range(1000):  # Much longer than limit
            long_history.append({
                'timestamp': 1234567890.0 + i,
                'user': f'User message {i}' * 100,  # Very long messages
                'assistant': f'Assistant response {i}' * 100
            })
        
        # Mock successful response
        mock_response = {
            'body': Mock()
        }
        mock_response['body'].iter_events.return_value = [
            {
                'chunk': {
                    'bytes': json.dumps({
                        'type': 'content_block_delta',
                        'delta': {'text': 'Response'}
                    }).encode()
                }
            },
            {
                'chunk': {
                    'bytes': json.dumps({'type': 'message_stop'}).encode()
                }
            }
        ]
        mock_bedrock_client.invoke_model_with_response_stream.return_value = mock_response
        
        result = await service.generate_response(
            "New message",
            conversation_history=long_history
        )
        
        # Should limit history and still work
        assert result == "Response"
        
        # Verify request was made with limited history
        call_args = mock_bedrock_client.invoke_model_with_response_stream.call_args
        request_body = json.loads(call_args[1]['body'])
        # Should have limited number of messages (10 turns = 20 messages + 1 new = 21)
        assert len(request_body['messages']) == 21


class TestLLMServiceIntegration:
    """Integration tests for LLMService."""
    
    @pytest.mark.asyncio
    async def test_multiple_concurrent_requests(self, mock_bedrock_client):
        """Test handling multiple concurrent requests."""
        service = LLMService()
        service.client = mock_bedrock_client
        
        # Mock responses for concurrent requests
        def create_mock_response(response_text):
            mock_response = {
                'body': Mock()
            }
            mock_response['body'].iter_events.return_value = [
                {
                    'chunk': {
                        'bytes': json.dumps({
                            'type': 'content_block_delta',
                            'delta': {'text': response_text}
                        }).encode()
                    }
                },
                {
                    'chunk': {
                        'bytes': json.dumps({'type': 'message_stop'}).encode()
                    }
                }
            ]
            return mock_response
        
        # Mock multiple responses
        responses = [
            create_mock_response(f"Response {i}") for i in range(5)
        ]
        mock_bedrock_client.invoke_model_with_response_stream.side_effect = responses
        
        # Create concurrent requests
        tasks = [
            service.generate_response(f"Message {i}") for i in range(5)
        ]
        
        results = await asyncio.gather(*tasks)
        
        assert len(results) == 5
        for i, result in enumerate(results):
            assert result == f"Response {i}"
    
    @pytest.mark.asyncio
    async def test_conversation_context_persistence(self, mock_bedrock_client):
        """Test that conversation context is properly maintained."""
        service = LLMService()
        service.client = mock_bedrock_client
        
        # Mock response
        mock_response = {
            'body': Mock()
        }
        mock_response['body'].iter_events.return_value = [
            {
                'chunk': {
                    'bytes': json.dumps({
                        'type': 'content_block_delta',
                        'delta': {'text': 'Contextual response'}
                    }).encode()
                }
            },
            {
                'chunk': {
                    'bytes': json.dumps({'type': 'message_stop'}).encode()
                }
            }
        ]
        mock_bedrock_client.invoke_model_with_response_stream.return_value = mock_response
        
        # Build conversation history
        history = [
            {'timestamp': 1, 'user': 'Hello', 'assistant': 'Hi there!'},
            {'timestamp': 2, 'user': 'How are you?', 'assistant': 'I am well!'}
        ]
        
        result = await service.generate_response(
            "Tell me about our previous conversation",
            conversation_history=history
        )
        
        assert result == "Contextual response"
        
        # Verify that history was included in request
        call_args = mock_bedrock_client.invoke_model_with_response_stream.call_args
        request_body = json.loads(call_args[1]['body'])
        messages = request_body['messages']
        
        # Should include history + new message
        assert len(messages) == 5  # 2 history turns (4 messages) + 1 new = 5
        assert messages[0]['content'] == 'Hello'
        assert messages[1]['content'] == 'Hi there!'
        assert messages[-1]['content'] == 'Tell me about our previous conversation'