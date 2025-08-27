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
    
    def __init__(self, base_url: str = None):
        """Initialize KoOala API client.
        
        Args:
            base_url: Base URL for KoOala API (default from env)
            api_key: API key for authentication (default from env)
        """
        self.base_url = base_url or os.getenv('KOOALA_API_URL', 'https://kooala.tassoo.uk')
        self.user_id = None
        self._cache = {}
        self._cache_ttl = 300  # 5 minutes cache TTL
        self.logger = logging.getLogger('KoOalaClient')
        
    async def _make_request(
        self,
        method: str,
        endpoint: str,
        session_token: str = None,
        data: Optional[Dict] = None,
        params: Optional[Dict] = None,
        use_cache: bool = False
    ) -> Optional[Dict]:
        """Make HTTP request to KoOala API.
        
        Args:
            method: HTTP method (GET, POST, PATCH, etc.)
            endpoint: API endpoint path
            session_token: session token for auth
            data: Request body data
            params: Query parameters
            use_cache: Whether to use cached response
            
        Returns:
            Response data or None if error
        """
        if not session_token:
            self.logger.warning("No session token provided for KoOala API request")

        url = f"{self.base_url}{endpoint}"
        
        # Check cache for GET requests
        if method == 'GET' and use_cache:
            cache_key = hashlib.md5(f"{url}:{json.dumps(params or {})}".encode()).hexdigest()
            if cache_key in self._cache:
                cached_data, cached_time = self._cache[cache_key]
                if time.time() - cached_time < self._cache_ttl:
                    self.logger.debug(f"Using cached response for {endpoint}")
                    return cached_data
        
        headers = {'Content-Type': 'application/json', 'Authorization': f'Bearer {session_token}'}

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
                    self.logger.error(f"KoOala API error: {response.status_code} - {response.text}")
                    return None
                    
        except Exception as e:
            self.logger.error(f"Request to KoOala API failed: {str(e)}")
            return None

    async def get_user_profile(self, session_token: str) -> Optional[Dict]:
        """Get current user profile information."""
        return await self._make_request('GET', '/users/profile', session_token=session_token, use_cache=True)
    
    async def get_user_survey(self, session_token: str) -> Optional[Dict]:
        """Get user's survey responses."""
        return await self._make_request('GET', '/users/survey/result', session_token=session_token, use_cache=True)
    
    async def get_user_sounds(self, session_token: str) -> Optional[List[Dict]]:
        """Get user's saved sounds."""
        return await self._make_request('GET', '/users/sounds', session_token=session_token, use_cache=True)
    
    async def search_sounds(self, query: str, category: Optional[str] = None, session_token: str = None) -> Optional[List[Dict]]:
        """Search for sounds in the catalog."""
        params = {'q': query}
        if category:
            params['category'] = category
        return await self._make_request('GET', '/sounds/search', session_token=session_token, params=params, use_cache=True)
    
    async def get_user_chats(self, limit: int = 10, session_token: str = None) -> Optional[List[Dict]]:
        """Get user's chat history."""
        params = {'limit': limit}
        return await self._make_request('GET', '/users/chats', session_token=session_token, params=params, use_cache=False)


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
        self.logger = logging.getLogger('MCPServer')
        self.jwt_token = None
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

    async def initialize(self, jwt_token: str = None) -> bool:
        """Initialize the MCP server with JWT token.
        
        Args:
            jwt_token: JWT token for authentication
            
        Returns:
            True if initialization successful
        """
        if jwt_token:
            self.jwt_token = jwt_token
            self.authenticated = True
            self.logger.info("MCPServer initialized with JWT token")
            return True
        else:
            self.logger.warning("MCPServer initialized without JWT token")
            self.authenticated = False
            return False
    
    async def get_user_context(self, **kwargs) -> MCPToolResponse:
        """Get comprehensive user context including profile and preferences.
        
        Returns user profile, survey data, and preferred sounds as context
        for the LLM to provide personalized responses.
        """
        try:
            # Fetch user data in parallel
            profile_task = self.client.get_user_profile(self.jwt_token)
            survey_task = self.client.get_user_survey(self.jwt_token)

            profile, survey = await asyncio.gather(
                profile_task, survey_task
            )
            
            context = {
                'profile': profile,
                'survey_responses': survey,
                'timestamp': datetime.now().isoformat()
            }
            
            return MCPToolResponse(
                success=True,
                data=context,
                metadata={'tool': 'get_user_context'}
            )
            
        except Exception as e:
            self.logger.error(f"Failed to get user context: {str(e)}")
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
            results = await self.client.search_sounds(query, category, self.jwt_token)
            
            return MCPToolResponse(
                success=True,
                data={'sounds': results, 'query': query, 'category': category},
                metadata={'tool': 'search_sounds', 'count': len(results) if results else 0}
            )
            
        except Exception as e:
            self.logger.error(f"Sound search failed: {str(e)}")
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
            survey = await self.client.get_user_survey(self.jwt_token)
            sounds = await self.client.get_user_sounds(self.jwt_token)
            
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
            self.logger.error(f"Failed to get user preferences: {str(e)}")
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
            chats = await self.client.get_user_chats(limit, self.jwt_token)
            
            return MCPToolResponse(
                success=True,
                data={'messages': chats, 'count': len(chats) if chats else 0},
                metadata={'tool': 'get_chat_history', 'limit': limit}
            )
            
        except Exception as e:
            self.logger.error(f"Failed to get chat history: {str(e)}")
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
            profile = await self.client.get_user_profile(self.jwt_token)
            survey = await self.client.get_user_survey(self.jwt_token)
            sounds = await self.client.get_user_sounds(self.jwt_token)
            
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
            self.logger.error(f"Failed to get recommendations: {str(e)}")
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
            sounds = await self.client.search_sounds('', category=category, session_token=self.jwt_token)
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
        self.logger = logging.getLogger('MCPService')
        self.initialized = False
        
    async def initialize(self, user_session: Optional[Dict] = None) -> bool:
        """Initialize MCP service with user session.
        
        Args:
            user_session: Optional user session data with JWT token
            
        Returns:
            True if initialization successful
        """
        try:
            # Get JWT token from session data
            jwt_token = None
            if user_session:
                jwt_token = user_session.get('jwt_token')
            
            # Initialize server with JWT token
            self.initialized = await self.server.initialize(jwt_token)
            
            if self.initialized:
                self.logger.info("MCP Service initialized successfully")
            else:
                self.logger.warning("MCP Service initialized without authentication")
            
            return self.initialized
            
        except Exception as e:
            self.logger.error(f"Failed to initialize MCP Service: {str(e)}")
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
                'timestamp': datetime.now().isoformat(),
                'context_type': context_type,
                'authenticated': self.server.authenticated
            }
            
        except Exception as e:
            self.logger.error(f"Failed to get context for prompt: {str(e)}")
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
            self.logger.error(f"Tool execution failed: {tool_name} - {str(e)}")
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
        
        # Add header explaining this is user-specific context
        formatted_parts.append("\n## Current User Context")
        formatted_parts.append("The following information is available about the current user to help personalize your responses:")
        
        # Format user profile
        if 'user' in context:
            user_data = context['user']
            if 'profile' in user_data:
                profile = user_data['profile']
                formatted_parts.append(f"\n### User Information")
                formatted_parts.append(f"- Name: {profile.get('name', 'User')}")
                if 'preferences' in profile:
                    formatted_parts.append(f"- General Preferences: {profile['preferences']}")
            
            # Format survey responses
            if 'survey_responses' in user_data:
                survey = user_data['survey_responses']
                if survey:
                    formatted_parts.append(f"\n### Sleep Profile")
                    if 'sleep_quality' in survey:
                        formatted_parts.append(f"- Sleep Quality: {survey['sleep_quality']}")
                    if 'sleep_issues' in survey:
                        formatted_parts.append(f"- Sleep Challenges: {', '.join(survey['sleep_issues'])}")
                    if 'preferred_sounds' in survey:
                        formatted_parts.append(f"- Sound Preferences: {', '.join(survey['preferred_sounds'])}")
        
        # Format preferences
        if 'preferences' in context:
            prefs = context['preferences']
            formatted_parts.append(f"\n### User Preferences")
            
            if 'favorite_sounds' in prefs and prefs['favorite_sounds']:
                sound_names = [s.get('name', 'Unknown') for s in prefs['favorite_sounds'][:3]]
                formatted_parts.append(f"- Favorite Sounds: {', '.join(sound_names)}")
            
            if 'sound_categories' in prefs and prefs['sound_categories']:
                formatted_parts.append(f"- Preferred Categories: {', '.join(prefs['sound_categories'][:3])}")
            
            if 'sleep_patterns' in prefs:
                patterns = prefs['sleep_patterns']
                if patterns:
                    formatted_parts.append(f"- Typical Sleep Time: {patterns.get('sleep_time', 'Not specified')}")
                    formatted_parts.append(f"- Typical Wake Time: {patterns.get('wake_time', 'Not specified')}")
        
        # Format recent conversations
        if 'recent_chats' in context:
            chats = context['recent_chats']
            if chats and 'messages' in chats and chats['messages']:
                formatted_parts.append(f"\n### Recent Topics Discussed")
                # Extract topics from recent messages (simplified)
                recent_topics = []
                for msg in chats['messages'][:3]:
                    if isinstance(msg, dict) and 'content' in msg:
                        # Extract key topics (simplified extraction)
                        content = msg['content'][:100]  # First 100 chars
                        recent_topics.append(f"- {content}...")
                if recent_topics:
                    formatted_parts.extend(recent_topics)
        
        # Format recommendations
        if 'recommendations' in context:
            recs = context['recommendations']
            formatted_parts.append(f"\n### Personalized Recommendations")
            
            if 'recommended_sounds' in recs and recs['recommended_sounds']:
                formatted_parts.append("- New sounds to explore:")
                for rec in recs['recommended_sounds'][:2]:
                    if 'category' in rec:
                        formatted_parts.append(f"  • {rec['category']} sounds")
            
            if 'sleep_tips' in recs and recs['sleep_tips']:
                formatted_parts.append("- Helpful tips:")
                for tip in recs['sleep_tips'][:2]:
                    formatted_parts.append(f"  • {tip}")
        
        # Add instructions on how to use this context
        formatted_parts.append(f"\n### How to Use This Context")
        formatted_parts.append("- Naturally incorporate these preferences into your conversation")
        formatted_parts.append("- Reference favorite sounds or categories when relevant")
        formatted_parts.append("- Be aware of sleep patterns without explicitly mentioning them")
        formatted_parts.append("- Use this information to make personalized, empathetic responses")
        
        # Join all parts
        if len(formatted_parts) > 2:  # More than just headers
            return "\n".join(formatted_parts)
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