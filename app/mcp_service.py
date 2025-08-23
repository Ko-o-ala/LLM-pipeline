"""MCP (Model Context Protocol) integration service for KoOala API.

This module provides MCP server functionality that connects to the KoOala API,
allowing the LLM to access user data, surveys, sounds, and other resources
to provide contextual responses.

Key Features:
1. MCP Server implementation for KoOala API endpoints
2. Authentication and session management
3. Caching for frequently accessed data
4. Tools for user profiles, surveys, sounds, and chats
5. Integration with AWS Bedrock Claude via the LLM service

Architecture:
- MCPServer: Main server class handling MCP protocol
- KoOalaClient: HTTP client for KoOala API
- Tool definitions for various API endpoints
- Response formatting for LLM context
"""

import json
import logging
import os
from typing import Dict, List, Optional, Any, AsyncGenerator
from datetime import datetime, timedelta
import asyncio
import httpx
from pydantic import BaseModel, Field
from flask import current_app
from dotenv import load_dotenv
import hashlib
import time

# Load environment variables
load_dotenv()

logger = logging.getLogger(__name__)


class MCPToolResponse(BaseModel):
    """Standard response format for MCP tools."""
    success: bool
    data: Optional[Any] = None
    error: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


class KoOalaClient:
    """HTTP client for interacting with KoOala API.
    
    Handles authentication, request formatting, and response parsing
    for all KoOala API endpoints.
    """
    
    def __init__(self, base_url: str = None, api_key: str = None):
        """Initialize KoOala API client.
        
        Args:
            base_url: Base URL for KoOala API (default from env)
            api_key: API key for authentication (default from env)
        """
        self.base_url = base_url or os.getenv('KOOALA_API_URL', 'https://kooala.tassoo.uk')
        self.api_key = api_key or os.getenv('KOOALA_API_KEY', '')
        self.session_token = None
        self.user_id = None
        self._cache = {}
        self._cache_ttl = 300  # 5 minutes cache TTL
        
    async def _make_request(
        self,
        method: str,
        endpoint: str,
        data: Optional[Dict] = None,
        params: Optional[Dict] = None,
        use_cache: bool = False
    ) -> Optional[Dict]:
        """Make HTTP request to KoOala API.
        
        Args:
            method: HTTP method (GET, POST, PATCH, etc.)
            endpoint: API endpoint path
            data: Request body data
            params: Query parameters
            use_cache: Whether to use cached response
            
        Returns:
            Response data or None if error
        """
        url = f"{self.base_url}{endpoint}"
        
        # Check cache for GET requests
        if method == 'GET' and use_cache:
            cache_key = hashlib.md5(f"{url}:{json.dumps(params or {})}".encode()).hexdigest()
            if cache_key in self._cache:
                cached_data, cached_time = self._cache[cache_key]
                if time.time() - cached_time < self._cache_ttl:
                    logger.debug(f"Using cached response for {endpoint}")
                    return cached_data
        
        headers = {
            'Content-Type': 'application/json'
        }
        
        # Add authentication headers
        if self.api_key:
            headers['X-API-Key'] = self.api_key
        if self.session_token:
            headers['Authorization'] = f'Bearer {self.session_token}'
        
        try:
            async with httpx.AsyncClient() as client:
                response = await client.request(
                    method=method,
                    url=url,
                    headers=headers,
                    json=data,
                    params=params,
                    timeout=30.0
                )
                
                if response.status_code == 200:
                    response_data = response.json()
                    
                    # Cache successful GET responses
                    if method == 'GET' and use_cache:
                        self._cache[cache_key] = (response_data, time.time())
                    
                    return response_data
                else:
                    logger.error(f"KoOala API error: {response.status_code} - {response.text}")
                    return None
                    
        except Exception as e:
            logger.error(f"Request to KoOala API failed: {str(e)}")
            return None
    
    async def login(self, email: str, password: str) -> bool:
        """Authenticate with KoOala API.
        
        Args:
            email: User email
            password: User password
            
        Returns:
            True if login successful, False otherwise
        """
        response = await self._make_request(
            'POST',
            '/users/login',
            data={'email': email, 'password': password}
        )
        
        if response and 'token' in response:
            self.session_token = response['token']
            self.user_id = response.get('userId')
            logger.info(f"Successfully authenticated with KoOala API for user {self.user_id}")
            return True
        return False
    
    async def get_user_profile(self) -> Optional[Dict]:
        """Get current user profile information."""
        return await self._make_request('GET', '/users/profile', use_cache=True)
    
    async def get_user_survey(self) -> Optional[Dict]:
        """Get user's survey responses."""
        return await self._make_request('GET', '/users/survey/result', use_cache=True)
    
    async def get_user_sounds(self) -> Optional[List[Dict]]:
        """Get user's preferred sounds."""
        response = await self._make_request('GET', '/users/sounds', use_cache=True)
        return response.get('sounds', []) if response else None
    
    async def search_sounds(self, query: str, category: Optional[str] = None) -> Optional[List[Dict]]:
        """Search for sounds in the catalog.
        
        Args:
            query: Search query
            category: Optional category filter
            
        Returns:
            List of matching sounds
        """
        params = {'q': query}
        if category:
            params['category'] = category
        
        response = await self._make_request('GET', '/sounds/search', params=params)
        return response.get('results', []) if response else None
    
    async def get_user_chats(self, limit: int = 10) -> Optional[List[Dict]]:
        """Get user's recent chat history.
        
        Args:
            limit: Maximum number of chats to retrieve
            
        Returns:
            List of chat messages
        """
        params = {'limit': limit}
        response = await self._make_request('GET', '/chats/history', params=params)
        return response.get('chats', []) if response else None


class MCPServer:
    """MCP Server implementation for KoOala API integration.
    
    Provides tools and resources that the LLM can use to access
    contextual information from the KoOala platform.
    """
    
    def __init__(self, kooala_client: Optional[KoOalaClient] = None):
        """Initialize MCP Server.
        
        Args:
            kooala_client: Optional KoOala API client instance
        """
        self.client = kooala_client or KoOalaClient()
        self.tools = self._register_tools()
        self.authenticated = False
        
    def _register_tools(self) -> Dict[str, callable]:
        """Register available MCP tools.
        
        Returns:
            Dictionary mapping tool names to handler functions
        """
        return {
            'get_user_context': self.get_user_context,
            'search_sounds': self.search_sounds,
            'get_user_preferences': self.get_user_preferences,
            'get_chat_history': self.get_chat_history,
            'get_recommended_content': self.get_recommended_content
        }
    
    async def initialize(self, credentials: Optional[Dict[str, str]] = None) -> bool:
        """Initialize MCP server with authentication.
        
        Args:
            credentials: Optional dict with 'email' and 'password'
            
        Returns:
            True if initialization successful
        """
        if credentials:
            self.authenticated = await self.client.login(
                credentials['email'],
                credentials['password']
            )
        else:
            # Try to use API key authentication
            self.authenticated = self.client.api_key is not None
        
        return self.authenticated
    
    async def get_user_context(self, **kwargs) -> MCPToolResponse:
        """Get comprehensive user context including profile and preferences.
        
        Returns user profile, survey data, and preferred sounds as context
        for the LLM to provide personalized responses.
        """
        try:
            # Fetch user data in parallel
            profile_task = self.client.get_user_profile()
            survey_task = self.client.get_user_survey()
            sounds_task = self.client.get_user_sounds()
            
            profile, survey, sounds = await asyncio.gather(
                profile_task, survey_task, sounds_task
            )
            
            context = {
                'profile': profile,
                'survey_responses': survey,
                'preferred_sounds': sounds,
                'timestamp': datetime.utcnow().isoformat()
            }
            
            return MCPToolResponse(
                success=True,
                data=context,
                metadata={'tool': 'get_user_context'}
            )
            
        except Exception as e:
            logger.error(f"Failed to get user context: {str(e)}")
            return MCPToolResponse(
                success=False,
                error=str(e),
                metadata={'tool': 'get_user_context'}
            )
    
    async def search_sounds(self, query: str, category: Optional[str] = None, **kwargs) -> MCPToolResponse:
        """Search for sounds in the KoOala catalog.
        
        Args:
            query: Search query string
            category: Optional category filter
            
        Returns:
            List of matching sounds with metadata
        """
        try:
            results = await self.client.search_sounds(query, category)
            
            return MCPToolResponse(
                success=True,
                data={'sounds': results, 'query': query, 'category': category},
                metadata={'tool': 'search_sounds', 'count': len(results) if results else 0}
            )
            
        except Exception as e:
            logger.error(f"Sound search failed: {str(e)}")
            return MCPToolResponse(
                success=False,
                error=str(e),
                metadata={'tool': 'search_sounds'}
            )
    
    async def get_user_preferences(self, **kwargs) -> MCPToolResponse:
        """Get detailed user preferences from survey and activity data.
        
        Analyzes user's survey responses and activity to determine
        preferences for sleep sounds, categories, and features.
        """
        try:
            survey = await self.client.get_user_survey()
            sounds = await self.client.get_user_sounds()
            
            preferences = {
                'survey_data': survey,
                'favorite_sounds': sounds[:5] if sounds else [],
                'sound_categories': self._extract_categories(sounds),
                'sleep_patterns': self._extract_sleep_patterns(survey),
                'timestamp': datetime.utcnow().isoformat()
            }
            
            return MCPToolResponse(
                success=True,
                data=preferences,
                metadata={'tool': 'get_user_preferences'}
            )
            
        except Exception as e:
            logger.error(f"Failed to get user preferences: {str(e)}")
            return MCPToolResponse(
                success=False,
                error=str(e),
                metadata={'tool': 'get_user_preferences'}
            )
    
    async def get_chat_history(self, limit: int = 10, **kwargs) -> MCPToolResponse:
        """Get user's recent chat history for context.
        
        Args:
            limit: Maximum number of messages to retrieve
            
        Returns:
            Recent chat messages for context
        """
        try:
            chats = await self.client.get_user_chats(limit)
            
            return MCPToolResponse(
                success=True,
                data={'messages': chats, 'count': len(chats) if chats else 0},
                metadata={'tool': 'get_chat_history', 'limit': limit}
            )
            
        except Exception as e:
            logger.error(f"Failed to get chat history: {str(e)}")
            return MCPToolResponse(
                success=False,
                error=str(e),
                metadata={'tool': 'get_chat_history'}
            )
    
    async def get_recommended_content(self, **kwargs) -> MCPToolResponse:
        """Get personalized content recommendations for the user.
        
        Uses user preferences and history to generate recommendations
        for sounds, features, and sleep improvement tips.
        """
        try:
            # Get user data for recommendations
            profile = await self.client.get_user_profile()
            survey = await self.client.get_user_survey()
            sounds = await self.client.get_user_sounds()
            
            # Generate recommendations based on user data
            recommendations = {
                'recommended_sounds': await self._get_sound_recommendations(survey, sounds),
                'sleep_tips': self._generate_sleep_tips(survey),
                'new_features': self._suggest_features(profile, survey),
                'timestamp': datetime.utcnow().isoformat()
            }
            
            return MCPToolResponse(
                success=True,
                data=recommendations,
                metadata={'tool': 'get_recommended_content'}
            )
            
        except Exception as e:
            logger.error(f"Failed to get recommendations: {str(e)}")
            return MCPToolResponse(
                success=False,
                error=str(e),
                metadata={'tool': 'get_recommended_content'}
            )
    
    def _extract_categories(self, sounds: Optional[List[Dict]]) -> List[str]:
        """Extract unique categories from user's sounds."""
        if not sounds:
            return []
        
        categories = set()
        for sound in sounds:
            if 'category' in sound:
                categories.add(sound['category'])
        
        return list(categories)
    
    def _extract_sleep_patterns(self, survey: Optional[Dict]) -> Dict:
        """Extract sleep pattern information from survey data."""
        if not survey:
            return {}
        
        return {
            'sleep_time': survey.get('usual_sleep_time'),
            'wake_time': survey.get('usual_wake_time'),
            'sleep_quality': survey.get('sleep_quality'),
            'sleep_issues': survey.get('sleep_issues', [])
        }
    
    async def _get_sound_recommendations(self, survey: Dict, current_sounds: List[Dict]) -> List[Dict]:
        """Generate sound recommendations based on user data."""
        recommendations = []
        
        # Get categories user hasn't tried
        current_categories = self._extract_categories(current_sounds)
        all_categories = ['nature', 'white_noise', 'meditation', 'rain', 'ocean', 'forest']
        new_categories = [c for c in all_categories if c not in current_categories]
        
        # Search for sounds in new categories
        for category in new_categories[:3]:  # Limit to 3 recommendations
            sounds = await self.client.search_sounds('', category=category)
            if sounds:
                recommendations.append({
                    'category': category,
                    'sound': sounds[0],
                    'reason': f"Based on your preferences, you might enjoy {category} sounds"
                })
        
        return recommendations
    
    def _generate_sleep_tips(self, survey: Optional[Dict]) -> List[str]:
        """Generate personalized sleep tips based on survey data."""
        tips = []
        
        if not survey:
            return ['Consider completing your sleep survey for personalized recommendations']
        
        sleep_quality = survey.get('sleep_quality', 'average')
        if sleep_quality in ['poor', 'very_poor']:
            tips.append('Try establishing a consistent bedtime routine')
            tips.append('Consider using calming sounds 30 minutes before sleep')
        
        sleep_issues = survey.get('sleep_issues', [])
        if 'difficulty_falling_asleep' in sleep_issues:
            tips.append('Progressive muscle relaxation with guided meditation sounds may help')
        if 'frequent_waking' in sleep_issues:
            tips.append('Continuous white noise can help maintain deeper sleep')
        
        return tips[:3]  # Limit to 3 tips
    
    def _suggest_features(self, profile: Dict, survey: Dict) -> List[str]:
        """Suggest app features based on user profile and preferences."""
        suggestions = []
        
        if profile and not profile.get('premium_user'):
            suggestions.append('Premium features include advanced sound mixing and scheduling')
        
        if survey and survey.get('uses_timer') == False:
            suggestions.append('Try the sleep timer to automatically stop sounds after you fall asleep')
        
        return suggestions


class MCPService:
    """Main service for MCP integration with the LLM pipeline.
    
    Coordinates between the MCP server, KoOala API, and LLM service
    to provide context-aware responses.
    """
    
    def __init__(self):
        """Initialize MCP Service."""
        self.server = MCPServer()
        self.initialized = False
        
    async def initialize(self, user_session: Optional[Dict] = None) -> bool:
        """Initialize MCP service with user session.
        
        Args:
            user_session: Optional user session data with credentials
            
        Returns:
            True if initialization successful
        """
        try:
            # Try to authenticate with provided session or environment credentials
            if user_session and 'email' in user_session:
                credentials = {
                    'email': user_session['email'],
                    'password': user_session.get('password')
                }
            else:
                # Use environment variables as fallback
                email = os.getenv('KOOALA_USER_EMAIL')
                password = os.getenv('KOOALA_USER_PASSWORD')
                if email and password:
                    credentials = {'email': email, 'password': password}
                else:
                    credentials = None
            
            self.initialized = await self.server.initialize(credentials)
            
            if self.initialized:
                logger.info("MCP Service initialized successfully")
            else:
                logger.warning("MCP Service initialized without authentication")
            
            return self.initialized
            
        except Exception as e:
            logger.error(f"Failed to initialize MCP Service: {str(e)}")
            return False
    
    async def get_context_for_prompt(self, prompt: str, context_type: str = 'full') -> Dict[str, Any]:
        """Get relevant context for a user prompt.
        
        Args:
            prompt: User's input prompt
            context_type: Type of context to retrieve ('full', 'minimal', 'preferences')
            
        Returns:
            Context data to be included with the LLM prompt
        """
        context = {}
        
        try:
            if context_type == 'full':
                # Get comprehensive user context
                user_context = await self.server.get_user_context()
                if user_context.success:
                    context['user'] = user_context.data
                
                # Get recent chat history for continuity
                chat_history = await self.server.get_chat_history(limit=5)
                if chat_history.success:
                    context['recent_chats'] = chat_history.data
                
                # Get recommendations
                recommendations = await self.server.get_recommended_content()
                if recommendations.success:
                    context['recommendations'] = recommendations.data
                    
            elif context_type == 'minimal':
                # Just get basic user profile
                user_context = await self.server.get_user_context()
                if user_context.success:
                    context['user'] = {
                        'profile': user_context.data.get('profile'),
                        'preferred_sounds': user_context.data.get('preferred_sounds', [])[:3]
                    }
                    
            elif context_type == 'preferences':
                # Focus on user preferences
                preferences = await self.server.get_user_preferences()
                if preferences.success:
                    context['preferences'] = preferences.data
            
            # Add metadata
            context['metadata'] = {
                'timestamp': datetime.utcnow().isoformat(),
                'context_type': context_type,
                'authenticated': self.server.authenticated
            }
            
        except Exception as e:
            logger.error(f"Failed to get context for prompt: {str(e)}")
            context['error'] = str(e)
        
        return context
    
    async def execute_tool(self, tool_name: str, parameters: Dict[str, Any]) -> MCPToolResponse:
        """Execute an MCP tool with given parameters.
        
        Args:
            tool_name: Name of the tool to execute
            parameters: Tool parameters
            
        Returns:
            Tool execution response
        """
        if tool_name not in self.server.tools:
            return MCPToolResponse(
                success=False,
                error=f"Unknown tool: {tool_name}",
                metadata={'tool': tool_name}
            )
        
        try:
            tool_handler = self.server.tools[tool_name]
            return await tool_handler(**parameters)
            
        except Exception as e:
            logger.error(f"Tool execution failed: {tool_name} - {str(e)}")
            return MCPToolResponse(
                success=False,
                error=str(e),
                metadata={'tool': tool_name}
            )
    
    def format_context_for_llm(self, context: Dict[str, Any]) -> str:
        """Format context data as a string for LLM system prompt.
        
        Args:
            context: Context dictionary from get_context_for_prompt
            
        Returns:
            Formatted context string for inclusion in system prompt
        """
        formatted_parts = []
        
        # Format user profile
        if 'user' in context:
            user_data = context['user']
            if 'profile' in user_data:
                profile = user_data['profile']
                formatted_parts.append(f"User Profile: {profile.get('name', 'User')}")
                if 'preferences' in profile:
                    formatted_parts.append(f"Preferences: {profile['preferences']}")
            
            # Format preferred sounds
            if 'preferred_sounds' in user_data:
                sounds = user_data['preferred_sounds']
                if sounds:
                    sound_names = [s.get('name', 'Unknown') for s in sounds[:3]]
                    formatted_parts.append(f"Favorite Sounds: {', '.join(sound_names)}")
        
        # Format preferences
        if 'preferences' in context:
            prefs = context['preferences']
            if 'sleep_patterns' in prefs:
                patterns = prefs['sleep_patterns']
                if patterns:
                    formatted_parts.append(f"Sleep Schedule: {patterns.get('sleep_time', 'N/A')} - {patterns.get('wake_time', 'N/A')}")
        
        # Format recommendations
        if 'recommendations' in context:
            recs = context['recommendations']
            if 'sleep_tips' in recs and recs['sleep_tips']:
                formatted_parts.append(f"Relevant Tips: {recs['sleep_tips'][0]}")
        
        # Join all parts
        if formatted_parts:
            return "\n".join([
                "=== User Context ===",
                *formatted_parts,
                "==================="
            ])
        else:
            return ""


# Singleton instance
_mcp_service_instance = None


def get_mcp_service() -> MCPService:
    """Get or create MCP service singleton instance.
    
    Returns:
        MCPService instance
    """
    global _mcp_service_instance
    if _mcp_service_instance is None:
        _mcp_service_instance = MCPService()
    return _mcp_service_instance