"""Kooala API Service for direct integration with sleep/health platform.

This module provides direct async integration with the Kooala API,
providing better concurrency and simpler architecture than subprocess-based approaches.

Key Features:
1. Async HTTP requests using aiohttp
2. Direct function calls for Bedrock tool use
3. Automatic token management
4. Comprehensive error handling
"""

import json
import logging
import aiohttp
from typing import Optional, Dict, Any, List
from datetime import datetime

logger = logging.getLogger(__name__)


class KooalaService:
    """Direct integration with Kooala Sleep API."""
    
    def __init__(self, base_url: str = "https://kooala.tassoo.uk"):
        """Initialize Kooala API service.
        
        Args:
            base_url: Base URL for Kooala API
        """
        self.base_url = base_url
        self.session: Optional[aiohttp.ClientSession] = None
        
    async def __aenter__(self):
        """Async context manager entry."""
        self.session = aiohttp.ClientSession()
        return self
        
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit."""
        if self.session:
            await self.session.close()
            
    async def ensure_session(self):
        """Ensure aiohttp session exists."""
        if not self.session:
            self.session = aiohttp.ClientSession()
            
    async def close(self):
        """Close the aiohttp session."""
        if self.session:
            await self.session.close()
            self.session = None
    
    def __del__(self):
        """Cleanup on deletion."""
        if self.session and not self.session.closed:
            try:
                asyncio.create_task(self.session.close())
            except RuntimeError:
                # Event loop might be closed
                pass
    
    async def _make_request(
        self, 
        method: str, 
        endpoint: str, 
        auth_token: Optional[str] = None,
        data: Optional[Dict] = None
    ) -> Dict[str, Any]:
        """Make async HTTP request to Kooala API.
        
        Args:
            method: HTTP method (GET, POST, etc.)
            endpoint: API endpoint path
            auth_token: JWT authentication token
            data: Request body data
            
        Returns:
            API response as dictionary
            
        Raises:
            Exception: On API errors
        """
        await self.ensure_session()
        
        headers = {"Content-Type": "application/json"}
        if auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"
            
        url = f"{self.base_url}{endpoint}"

        logger.debug(f"Making {method} request to {url} with headers {headers} and data {data}")
        
        try:
            if method.upper() == "GET":
                async with self.session.get(url, headers=headers) as response:
                    return await self._handle_response(response)
            elif method.upper() == "POST":
                async with self.session.post(url, headers=headers, json=data) as response:
                    return await self._handle_response(response)
            else:
                raise ValueError(f"Unsupported HTTP method: {method}")
                
        except aiohttp.ClientError as e:
            logger.error(f"HTTP request failed: {e}")
            raise Exception(f"API request failed: {str(e)}")
            
    async def _handle_response(self, response: aiohttp.ClientResponse) -> Dict[str, Any]:
        """Handle HTTP response and parse data.
        
        Args:
            response: aiohttp response object
            
        Returns:
            Parsed response data
            
        Raises:
            Exception: On non-200 status codes
        """
        try:
            response_data = await response.json()
            
            if response.status in (200, 201):
                return response_data
            else:
                error_msg = response_data.get("message", f"HTTP {response.status}")
                raise Exception(f"API Error ({response.status}): {error_msg}")
                
        except aiohttp.ContentTypeError:
            text_response = await response.text()
            if response.status in (200, 201):
                return {"raw_response": text_response}
            else:
                raise Exception(f"HTTP {response.status}: {text_response}")
    
    # User Profile Functions
    async def get_user_profile(self, auth_token: str) -> Dict[str, Any]:
        """Get user profile including survey data.
        
        Args:
            auth_token: JWT authentication token
            
        Returns:
            User profile data
        """
        try:
            response = await self._make_request("GET", "/users/profile", auth_token)
            
            if response.get("success"):
                return response.get("data", {})
            else:
                raise Exception(f"Failed to get user profile: {response}")
                
        except Exception as e:
            logger.error(f"Error getting user profile: {e}")
            raise
            
    async def get_user_survey(self, auth_token: str) -> Dict[str, Any]:
        """Get user survey results.
        
        Args:
            auth_token: JWT authentication token
            
        Returns:
            Survey data
        """
        try:
            response = await self._make_request("GET", "/users/survey/result", auth_token)
            
            if response.get("success"):
                return response.get("data", {})
            else:
                raise Exception(f"Failed to get survey results: {response}")
                
        except Exception as e:
            logger.error(f"Error getting survey results: {e}")
            raise
    
    # Sleep Data Functions
    async def get_daily_sleep_data(
        self, 
        auth_token: str, 
        user_id: str, 
        date: str
    ) -> Dict[str, Any]:
        """Get daily sleep data for a user.
        
        Args:
            auth_token: JWT authentication token
            user_id: User identifier
            date: Date in YYYY-MM-DD format
            
        Returns:
            Daily sleep data
        """
        try:
            endpoint = f"/sleep-data/{user_id}/{date}"
            response = await self._make_request("GET", endpoint, auth_token)
            return response
            
        except Exception as e:
            logger.error(f"Error getting daily sleep data: {e}")
            raise
            
    async def get_monthly_sleep_data(
        self, 
        auth_token: str, 
        user_id: str
    ) -> Dict[str, Any]:
        """Get monthly average sleep data.
        
        Args:
            auth_token: JWT authentication token
            user_id: User identifier
            
        Returns:
            Monthly sleep statistics
        """
        try:
            endpoint = f"/sleep-data/{user_id}/month-avg"
            response = await self._make_request("GET", endpoint, auth_token)
            
            if response.get("success"):
                return response.get("data", {})
            else:
                raise Exception(f"Failed to get monthly sleep data: {response}")
                
        except Exception as e:
            logger.error(f"Error getting monthly sleep data: {e}")
            raise
    
    # Sound Recommendations
    async def get_sound_recommendations(
        self, 
        auth_token: str, 
        user_id: str, 
        date: str
    ) -> Dict[str, Any]:
        """Get sound recommendations for better sleep.
        
        Args:
            auth_token: JWT authentication token
            user_id: User identifier
            date: Date in YYYY-MM-DD format
            
        Returns:
            Sound recommendations data
        """
        try:
            endpoint = f"/recommend-sound/{user_id}/{date}/results"
            response = await self._make_request("GET", endpoint, auth_token)
            return response
            
        except Exception as e:
            logger.error(f"Error getting sound recommendations: {e}")
            raise
    
    # Hardware Settings
    async def get_hardware_settings(self, auth_token: str) -> Dict[str, Any]:
        """Get hardware LED color settings.
        
        Args:
            auth_token: JWT authentication token
            
        Returns:
            Hardware settings data
        """
        try:
            response = await self._make_request("GET", "/users/get/hardware", auth_token)
            
            if response.get("success"):
                return response.get("data", {})
            else:
                raise Exception(f"Failed to get hardware settings: {response}")
                
        except Exception as e:
            logger.error(f"Error getting hardware settings: {e}")
            raise
            
    async def update_hardware_settings(
        self, 
        auth_token: str, 
        rgb_color: str
    ) -> Dict[str, Any]:
        """Update hardware LED color settings.
        
        Args:
            auth_token: JWT authentication token
            rgb_color: RGB color in hex format (e.g., #FF0000)
            
        Returns:
            Updated hardware settings
        """
        try:
            data = {"RGB": rgb_color}
            response = await self._make_request("POST", "/users/create/hardware", auth_token, data)
            
            if response.get("success"):
                return response.get("data", {})
            else:
                raise Exception(f"Failed to update hardware settings: {response}")
                
        except Exception as e:
            logger.error(f"Error updating hardware settings: {e}")
            raise
    
    # Tool interface for Bedrock integration
    def get_available_tools(self) -> List[Dict[str, Any]]:
        """Get tool definitions for AWS Bedrock Converse API.
        
        Returns:
            List of tool specifications in Bedrock format
        """
        return [
            {
                "toolSpec": {
                    "name": "get_user_profile",
                    "description": "Get user profile including survey data from Kooala API",
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "auth_token": {
                                    "type": "string",
                                    "description": "JWT authentication token"
                                }
                            },
                            "required": []
                        }
                    }
                }
            },
            {
                "toolSpec": {
                    "name": "get_user_survey", 
                    "description": "Get user survey results from Kooala API",
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "auth_token": {
                                    "type": "string",
                                    "description": "JWT authentication token"
                                }
                            },
                            "required": []
                        }
                    }
                }
            },
            {
                "toolSpec": {
                    "name": "get_daily_sleep_data",
                    "description": "Get sleep data for a specific user on a specific date",
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "auth_token": {
                                    "type": "string",
                                    "description": "JWT authentication token"
                                },
                                "user_id": {
                                    "type": "string",
                                    "description": "User ID"
                                },
                                "date": {
                                    "type": "string",
                                    "description": "Date in YYYY-MM-DD format"
                                }
                            },
                            "required": ["user_id", "date"]
                        }
                    }
                }
            },
            {
                "toolSpec": {
                    "name": "get_monthly_sleep_data",
                    "description": "Get monthly average sleep data for a user",
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "auth_token": {
                                    "type": "string",
                                    "description": "JWT authentication token"
                                },
                                "user_id": {
                                    "type": "string",
                                    "description": "User ID"
                                }
                            },
                            "required": ["user_id"]
                        }
                    }
                }
            },
            {
                "toolSpec": {
                    "name": "get_sound_recommendations",
                    "description": "Get sound recommendations for a user on a specific date",
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "auth_token": {
                                    "type": "string",
                                    "description": "JWT authentication token"
                                },
                                "user_id": {
                                    "type": "string",
                                    "description": "User ID"
                                },
                                "date": {
                                    "type": "string",
                                    "description": "Date in YYYY-MM-DD format"
                                }
                            },
                            "required": ["user_id", "date"]
                        }
                    }
                }
            },
            {
                "toolSpec": {
                    "name": "get_hardware_settings",
                    "description": "Get hardware LED color settings for the user",
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "auth_token": {
                                    "type": "string",
                                    "description": "JWT authentication token"
                                }
                            },
                            "required": []
                        }
                    }
                }
            },
            {
                "toolSpec": {
                    "name": "update_hardware_settings",
                    "description": "Update hardware LED color settings"
                                   "If user says something related to light (e.g, 불 켜줘, 무드등 켜줘, 조명 꺼줘, 불 색 바꿔줘, etc), use this tool to change the light color"
                                   "You can use hex color codes and can consider #000000 as off",
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "auth_token": {
                                    "type": "string",
                                    "description": "JWT authentication token"
                                },
                                "rgb_color": {
                                    "type": "string",
                                    "description": "RGB color in hex format (e.g., #FF0000)"
                                }
                            },
                            "required": ["rgb_color"]
                        }
                    }
                }
            }
        ]
    
    async def execute_tool(
        self, 
        tool_name: str, 
        tool_input: Dict[str, Any]
    ) -> str:
        """Execute a tool function and return formatted result.
        
        Args:
            tool_name: Name of the tool to execute
            tool_input: Input parameters for the tool
            
        Returns:
            Formatted string result for LLM consumption
        """
        auth_token = tool_input.get("auth_token")

        logger.info(f"Executing tool: {tool_name} with input: {tool_input}")
        
        try:
            if tool_name == "get_user_profile":
                data = await self.get_user_profile(auth_token)
                return self._format_user_profile(data)
                
            elif tool_name == "get_user_survey":
                data = await self.get_user_survey(auth_token)
                return self._format_survey_data(data)
                
            elif tool_name == "get_daily_sleep_data":
                data = await self.get_daily_sleep_data(
                    auth_token,
                    tool_input["user_id"],
                    tool_input["date"]
                )
                return f"Daily Sleep Data:\n{json.dumps(data, indent=2)}"
                
            elif tool_name == "get_monthly_sleep_data":
                data = await self.get_monthly_sleep_data(
                    auth_token,
                    tool_input["user_id"]
                )
                return self._format_monthly_sleep_data(data)
                
            elif tool_name == "get_sound_recommendations":
                data = await self.get_sound_recommendations(
                    auth_token,
                    tool_input["user_id"],
                    tool_input["date"]
                )
                return self._format_sound_recommendations(data)
                
            elif tool_name == "get_hardware_settings":
                data = await self.get_hardware_settings(auth_token)
                return self._format_hardware_settings(data)
                
            elif tool_name == "update_hardware_settings":
                data = await self.update_hardware_settings(
                    auth_token,
                    tool_input["rgb_color"]
                )
                return f"Hardware settings updated: RGB={data.get('RGB', 'N/A')}"
                
            else:
                return f"Unknown tool: {tool_name}"
                
        except Exception as e:
            logger.error(f"Tool execution error: {e}")
            return f"Error executing {tool_name}: {str(e)}"
    
    # Formatting helpers
    def _format_user_profile(self, data: Dict) -> str:
        """Format user profile data for LLM."""
        lines = [
            "User Profile:",
            f"Name: {data.get('name', 'N/A')}",
            f"Birth Date: {data.get('birthdate', 'N/A')}",
            f"Gender: {data.get('gender', 'N/A')}",
            f"User ID: {data.get('userID', 'N/A')}"
        ]
        
        survey = data.get('survey', {})
        if survey:
            lines.extend([
                "\nSurvey Data:",
                f"Sleep Goal: {survey.get('sleepGoal', 'N/A')}",
                f"Average Sleep Duration: {survey.get('averageSleepDuration', 'N/A')}",
                f"Usual Sleep Time: {survey.get('usualSleepTime', 'N/A')}",
                f"Usual Wake Time: {survey.get('usualWakeUpTime', 'N/A')}",
                f"Time to Fall Asleep: {survey.get('timeToFallAsleep', 'N/A')}",
                f"Stress Level: {survey.get('stressLevel', 'N/A')}"
            ])
            
            sleep_issues = survey.get('sleepIssues', [])
            if sleep_issues:
                lines.append(f"Sleep Issues: {', '.join(sleep_issues)}")
                
        return "\n".join(lines)
    
    def _format_survey_data(self, data: Dict) -> str:
        """Format survey data for LLM."""
        lines = ["Survey Results:"]
        
        key_fields = [
            ("sleepGoal", "Sleep Goal"),
            ("averageSleepDuration", "Average Sleep Duration"),
            ("usualSleepTime", "Usual Sleep Time"),
            ("usualWakeUpTime", "Usual Wake Time"),
            ("timeToFallAsleep", "Time to Fall Asleep"),
            ("stressLevel", "Stress Level"),
            ("exerciseFrequency", "Exercise Frequency"),
            ("caffeineIntakeLevel", "Caffeine Intake"),
            ("preferredSleepSound", "Preferred Sleep Sound"),
            ("calmingSoundType", "Calming Sound Type")
        ]
        
        for field, label in key_fields:
            value = data.get(field, 'N/A')
            lines.append(f"{label}: {value}")
            
        # Handle arrays
        for field, label in [
            ('sleepIssues', 'Sleep Issues'),
            ('emotionalSleepInterference', 'Emotional Interference'),
            ('sleepDevicesUsed', 'Devices Used')
        ]:
            values = data.get(field, [])
            if values:
                lines.append(f"{label}: {', '.join(values)}")
                
        return "\n".join(lines)
    
    def _format_monthly_sleep_data(self, data: Dict) -> str:
        """Format monthly sleep data for LLM."""
        return "\n".join([
            f"Monthly Sleep Data:",
            f"Month: {data.get('month', 'N/A')}",
            f"Average Sleep Score: {data.get('avgSleepScore', 'N/A')}",
            f"Average Total Sleep Duration: {data.get('avgTotalSleepDuration', 'N/A')} minutes"
        ])
    
    def _format_sound_recommendations(self, data: Dict) -> str:
        """Format sound recommendations for LLM."""
        lines = [
            "Sound Recommendations:",
            f"Recommendation: {data.get('recommendation_text', 'N/A')}"
        ]
        
        recommendations = data.get('data', [])
        if recommendations:
            lines.append("Recommended Sounds:")
            for rec in recommendations:
                lines.append(f"  Rank {rec.get('rank', 'N/A')}: {rec.get('filename', 'N/A')}")
                
        return "\n".join(lines)
    
    def _format_hardware_settings(self, data: Dict) -> str:
        """Format hardware settings for LLM."""
        return "\n".join([
            "Hardware LED Settings:",
            f"User ID: {data.get('userID', 'N/A')}",
            f"Hardware Enabled: {data.get('isHardware', 'N/A')}",
            f"RGB Color: {data.get('RGB', 'N/A')}"
        ])