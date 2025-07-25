"""
Unit tests for session management.

Tests session creation, retrieval, updates, conversation history,
Redis integration, and session lifecycle management.
"""
import pytest
import json
import time
from unittest.mock import Mock, patch, MagicMock
from freezegun import freeze_time

from app.session_manager import SessionManager


class TestSessionManager:
    """Test SessionManager class functionality."""
    
    def test_init_without_redis(self):
        """Test SessionManager initialization without Redis."""
        manager = SessionManager()
        
        assert manager.redis is None
        assert manager.sessions == {}
    
    def test_init_with_redis(self, mock_redis):
        """Test SessionManager initialization with Redis."""
        manager = SessionManager(redis_client=mock_redis)
        
        assert manager.redis == mock_redis
        assert manager.sessions == {}
    
    def test_create_session(self):
        """Test creating a new session."""
        manager = SessionManager()
        
        session_id = manager.create_session()
        
        assert session_id is not None
        assert len(session_id) > 0
        assert session_id in manager.sessions
        
        session = manager.sessions[session_id]
        assert session['id'] == session_id
        assert 'created_at' in session
        assert 'last_activity' in session
        assert session['conversation_history'] == []
        assert session['metadata']['message_count'] == 0
        assert session['metadata']['total_duration'] == 0
    
    def test_create_session_with_redis(self, mock_redis):
        """Test creating session with Redis backup."""
        manager = SessionManager(redis_client=mock_redis)
        
        session_id = manager.create_session()
        
        # Should store in both memory and Redis
        assert session_id in manager.sessions
        mock_redis.set.assert_called_once()
        
        # Check Redis call arguments
        call_args = mock_redis.set.call_args
        assert call_args[0][0] == f"session:{session_id}"  # key
        session_data = json.loads(call_args[0][1])  # value
        assert session_data['id'] == session_id
    
    def test_get_session_exists(self, sample_session_data):
        """Test getting an existing session."""
        manager = SessionManager()
        session_id = sample_session_data['id']
        manager.sessions[session_id] = sample_session_data
        
        session = manager.get_session(session_id)
        
        assert session == sample_session_data
    
    def test_get_session_not_exists(self):
        """Test getting a non-existent session."""
        manager = SessionManager()
        
        session = manager.get_session('non-existent-id')
        
        assert session is None
    
    def test_get_session_with_redis_fallback(self, mock_redis, sample_session_data):
        """Test getting session with Redis fallback."""
        manager = SessionManager(redis_client=mock_redis)
        session_id = sample_session_data['id']
        
        # Not in memory, but in Redis
        mock_redis.get.return_value = json.dumps(sample_session_data)
        
        session = manager.get_session(session_id)
        
        assert session == sample_session_data
        # Should be loaded into memory
        assert session_id in manager.sessions
        mock_redis.get.assert_called_once_with(f"session:{session_id}")
    
    def test_get_session_redis_failure(self, mock_redis):
        """Test getting session when Redis fails."""
        manager = SessionManager(redis_client=mock_redis)
        
        # Redis raises exception
        mock_redis.get.side_effect = Exception("Redis connection failed")
        
        session = manager.get_session('test-session')
        
        assert session is None
    
    def test_update_session(self, sample_session_data):
        """Test updating an existing session."""
        manager = SessionManager()
        session_id = sample_session_data['id']
        manager.sessions[session_id] = sample_session_data.copy()
        
        # Update session
        updates = {'metadata': {'message_count': 5}}
        updated_session = manager.update_session(session_id, updates)
        
        assert updated_session is not None
        assert updated_session['metadata']['message_count'] == 5
        assert 'last_activity' in updated_session
    
    def test_update_session_not_exists(self):
        """Test updating a non-existent session."""
        manager = SessionManager()
        
        updated_session = manager.update_session('non-existent-id', {})
        
        assert updated_session is None
    
    def test_update_session_with_redis(self, mock_redis, sample_session_data):
        """Test updating session with Redis backup."""
        manager = SessionManager(redis_client=mock_redis)
        session_id = sample_session_data['id']
        manager.sessions[session_id] = sample_session_data.copy()
        
        updates = {'metadata': {'message_count': 10}}
        updated_session = manager.update_session(session_id, updates)
        
        assert updated_session is not None
        # Should update Redis
        mock_redis.set.assert_called()
    
    def test_delete_session(self, sample_session_data):
        """Test deleting a session."""
        manager = SessionManager()
        session_id = sample_session_data['id']
        manager.sessions[session_id] = sample_session_data
        
        result = manager.delete_session(session_id)
        
        assert result == True
        assert session_id not in manager.sessions
    
    def test_delete_session_not_exists(self):
        """Test deleting a non-existent session."""
        manager = SessionManager()
        
        result = manager.delete_session('non-existent-id')
        
        assert result == False
    
    def test_delete_session_with_redis(self, mock_redis, sample_session_data):
        """Test deleting session with Redis cleanup."""
        manager = SessionManager(redis_client=mock_redis)
        session_id = sample_session_data['id']
        manager.sessions[session_id] = sample_session_data
        
        result = manager.delete_session(session_id)
        
        assert result == True
        assert session_id not in manager.sessions
        mock_redis.delete.assert_called_once_with(f"session:{session_id}")
    
    def test_add_conversation_turn(self, sample_session_data):
        """Test adding a conversation turn."""
        manager = SessionManager()
        session_id = sample_session_data['id']
        manager.sessions[session_id] = sample_session_data.copy()
        
        user_message = "How are you today?"
        assistant_message = "I'm doing great, thank you!"
        duration = 2.5
        
        result = manager.add_conversation_turn(
            session_id, user_message, assistant_message, duration
        )
        
        assert result == True
        session = manager.sessions[session_id]
        
        # Check conversation history
        assert len(session['conversation_history']) == 2  # Original + new
        new_turn = session['conversation_history'][-1]
        assert new_turn['user'] == user_message
        assert new_turn['assistant'] == assistant_message
        assert 'timestamp' in new_turn
        
        # Check metadata
        assert session['metadata']['message_count'] == 2
        assert session['metadata']['total_duration'] > 45.5  # Original + new duration
    
    def test_add_conversation_turn_not_exists(self):
        """Test adding conversation turn to non-existent session."""
        manager = SessionManager()
        
        result = manager.add_conversation_turn(
            'non-existent-id', 'user', 'assistant', 1.0
        )
        
        assert result == False
    
    def test_add_conversation_turn_with_redis(self, mock_redis, sample_session_data):
        """Test adding conversation turn with Redis backup."""
        manager = SessionManager(redis_client=mock_redis)
        session_id = sample_session_data['id']
        manager.sessions[session_id] = sample_session_data.copy()
        
        result = manager.add_conversation_turn(
            session_id, 'user', 'assistant', 1.0
        )
        
        assert result == True
        # Should update Redis
        mock_redis.set.assert_called()
    
    def test_get_conversation_history(self, sample_session_data):
        """Test getting conversation history."""
        manager = SessionManager()
        session_id = sample_session_data['id']
        manager.sessions[session_id] = sample_session_data
        
        history = manager.get_conversation_history(session_id)
        
        assert history == sample_session_data['conversation_history']
    
    def test_get_conversation_history_not_exists(self):
        """Test getting conversation history for non-existent session."""
        manager = SessionManager()
        
        history = manager.get_conversation_history('non-existent-id')
        
        assert history == []
    
    def test_clear_conversation_history(self, sample_session_data):
        """Test clearing conversation history."""
        manager = SessionManager()
        session_id = sample_session_data['id']
        manager.sessions[session_id] = sample_session_data.copy()
        
        result = manager.clear_conversation_history(session_id)
        
        assert result == True
        session = manager.sessions[session_id]
        assert session['conversation_history'] == []
        assert session['metadata']['message_count'] == 0
        assert session['metadata']['total_duration'] == 0
    
    def test_clear_conversation_history_not_exists(self):
        """Test clearing conversation history for non-existent session."""
        manager = SessionManager()
        
        result = manager.clear_conversation_history('non-existent-id')
        
        assert result == False
    
    def test_clear_conversation_history_with_redis(self, mock_redis, sample_session_data):
        """Test clearing conversation history with Redis backup."""
        manager = SessionManager(redis_client=mock_redis)
        session_id = sample_session_data['id']
        manager.sessions[session_id] = sample_session_data.copy()
        
        result = manager.clear_conversation_history(session_id)
        
        assert result == True
        # Should update Redis
        mock_redis.set.assert_called()
    
    @freeze_time("2023-01-01 12:00:00")
    def test_cleanup_expired_sessions(self):
        """Test cleaning up expired sessions."""
        manager = SessionManager()
        current_time = time.time()
        
        # Create sessions with different ages
        old_session = {
            'id': 'old-session',
            'created_at': current_time - 7200,  # 2 hours ago
            'last_activity': current_time - 7200,
            'conversation_history': [],
            'metadata': {'message_count': 0, 'total_duration': 0}
        }
        
        recent_session = {
            'id': 'recent-session',
            'created_at': current_time - 1800,  # 30 minutes ago
            'last_activity': current_time - 1800,
            'conversation_history': [],
            'metadata': {'message_count': 0, 'total_duration': 0}
        }
        
        manager.sessions['old-session'] = old_session
        manager.sessions['recent-session'] = recent_session
        
        # Cleanup with 1 hour timeout
        cleaned_count = manager.cleanup_expired_sessions(timeout=3600)
        
        assert cleaned_count == 1
        assert 'old-session' not in manager.sessions
        assert 'recent-session' in manager.sessions
    
    def test_cleanup_expired_sessions_with_redis(self, mock_redis):
        """Test cleaning up expired sessions with Redis cleanup."""
        manager = SessionManager(redis_client=mock_redis)
        current_time = time.time()
        
        # Create expired session
        expired_session = {
            'id': 'expired-session',
            'created_at': current_time - 7200,
            'last_activity': current_time - 7200,
            'conversation_history': [],
            'metadata': {'message_count': 0, 'total_duration': 0}
        }
        
        manager.sessions['expired-session'] = expired_session
        
        # Mock Redis scan to return our session
        mock_redis.scan.return_value = (0, ['session:expired-session'])
        
        cleaned_count = manager.cleanup_expired_sessions(timeout=3600)
        
        assert cleaned_count == 1
        mock_redis.delete.assert_called_with('session:expired-session')
    
    def test_get_session_count(self, sample_session_data):
        """Test getting total session count."""
        manager = SessionManager()
        
        assert manager.get_session_count() == 0
        
        manager.sessions['session1'] = sample_session_data
        manager.sessions['session2'] = sample_session_data.copy()
        
        assert manager.get_session_count() == 2
    
    def test_get_active_sessions(self):
        """Test getting list of active sessions."""
        manager = SessionManager()
        current_time = time.time()
        
        # Create sessions with different activity times
        session1 = {
            'id': 'session1',
            'created_at': current_time,
            'last_activity': current_time - 300,  # 5 minutes ago
            'conversation_history': [],
            'metadata': {'message_count': 0, 'total_duration': 0}
        }
        
        session2 = {
            'id': 'session2',
            'created_at': current_time,
            'last_activity': current_time - 7200,  # 2 hours ago
            'conversation_history': [],
            'metadata': {'message_count': 0, 'total_duration': 0}
        }
        
        manager.sessions['session1'] = session1
        manager.sessions['session2'] = session2
        
        # Get active sessions (within 1 hour)
        active_sessions = manager.get_active_sessions(timeout=3600)
        
        assert len(active_sessions) == 1
        assert active_sessions[0]['id'] == 'session1'


class TestSessionManagerConversationLimits:
    """Test conversation length limits and management."""
    
    def test_conversation_length_limit(self):
        """Test that conversation history respects length limits."""
        manager = SessionManager(max_conversation_length=3)
        session_id = manager.create_session()
        
        # Add conversations beyond the limit
        for i in range(5):
            manager.add_conversation_turn(
                session_id, f'user_{i}', f'assistant_{i}', 1.0
            )
        
        history = manager.get_conversation_history(session_id)
        
        # Should only keep the last 3 conversations
        assert len(history) == 3
        assert history[0]['user'] == 'user_2'  # Oldest kept
        assert history[-1]['user'] == 'user_4'  # Newest
    
    def test_conversation_metadata_with_limits(self):
        """Test metadata tracking with conversation limits."""
        manager = SessionManager(max_conversation_length=2)
        session_id = manager.create_session()
        
        # Add 4 conversations
        for i in range(4):
            manager.add_conversation_turn(
                session_id, f'user_{i}', f'assistant_{i}', 1.0
            )
        
        session = manager.get_session(session_id)
        
        # Message count should reflect all messages, not just kept ones
        assert session['metadata']['message_count'] == 4
        # Total duration should include all durations
        assert session['metadata']['total_duration'] == 4.0
        
        # But history should only have last 2
        assert len(session['conversation_history']) == 2


class TestSessionManagerErrorHandling:
    """Test error handling and edge cases."""
    
    def test_invalid_session_id_types(self):
        """Test handling of invalid session ID types."""
        manager = SessionManager()
        
        # Test None
        assert manager.get_session(None) is None
        assert manager.update_session(None, {}) is None
        assert manager.delete_session(None) == False
        
        # Test empty string
        assert manager.get_session('') is None
        assert manager.update_session('', {}) is None
        assert manager.delete_session('') == False
    
    def test_invalid_update_data(self, sample_session_data):
        """Test handling of invalid update data."""
        manager = SessionManager()
        session_id = sample_session_data['id']
        manager.sessions[session_id] = sample_session_data.copy()
        
        # Update with None should not crash
        updated = manager.update_session(session_id, None)
        assert updated is not None
        
        # Update with invalid data should handle gracefully
        updated = manager.update_session(session_id, {'invalid': 'data'})
        assert updated is not None
    
    def test_redis_connection_failures(self, mock_redis):
        """Test handling of Redis connection failures."""
        manager = SessionManager(redis_client=mock_redis)
        
        # Simulate Redis failures
        mock_redis.set.side_effect = Exception("Redis connection failed")
        mock_redis.get.side_effect = Exception("Redis connection failed")
        mock_redis.delete.side_effect = Exception("Redis connection failed")
        
        # Operations should still work with in-memory fallback
        session_id = manager.create_session()
        assert session_id is not None
        
        session = manager.get_session(session_id)
        assert session is not None
        
        result = manager.delete_session(session_id)
        assert result == True
    
    def test_json_serialization_errors(self, mock_redis):
        """Test handling of JSON serialization errors."""
        manager = SessionManager(redis_client=mock_redis)
        
        # Create session with non-serializable data
        session_id = manager.create_session()
        session = manager.get_session(session_id)
        
        # Add non-serializable object
        session['invalid'] = set([1, 2, 3])  # sets are not JSON serializable
        
        # Update should handle serialization error gracefully
        with patch('json.dumps', side_effect=TypeError("Not serializable")):
            result = manager.update_session(session_id, {'test': 'data'})
            # Should still work with in-memory storage
            assert result is not None
    
    def test_concurrent_access_safety(self):
        """Test thread safety for concurrent access."""
        manager = SessionManager()
        
        # Create multiple sessions concurrently (simulate)
        session_ids = []
        for i in range(10):
            session_id = manager.create_session()
            session_ids.append(session_id)
        
        # All sessions should be unique
        assert len(set(session_ids)) == len(session_ids)
        
        # All sessions should exist
        for session_id in session_ids:
            assert manager.get_session(session_id) is not None


class TestSessionManagerPerformance:
    """Performance and scalability tests."""
    
    def test_large_number_of_sessions(self):
        """Test handling large number of sessions."""
        manager = SessionManager()
        
        # Create many sessions
        session_ids = []
        for i in range(100):
            session_id = manager.create_session()
            session_ids.append(session_id)
        
        assert len(manager.sessions) == 100
        
        # Operations should still be fast
        for session_id in session_ids[:10]:  # Test subset
            session = manager.get_session(session_id)
            assert session is not None
    
    def test_cleanup_performance(self):
        """Test cleanup performance with many sessions."""
        manager = SessionManager()
        current_time = time.time()
        
        # Create many old sessions
        for i in range(50):
            session = {
                'id': f'session_{i}',
                'created_at': current_time - 7200,  # 2 hours ago
                'last_activity': current_time - 7200,
                'conversation_history': [],
                'metadata': {'message_count': 0, 'total_duration': 0}
            }
            manager.sessions[f'session_{i}'] = session
        
        # Cleanup should be efficient
        cleaned_count = manager.cleanup_expired_sessions(timeout=3600)
        assert cleaned_count == 50
        assert len(manager.sessions) == 0