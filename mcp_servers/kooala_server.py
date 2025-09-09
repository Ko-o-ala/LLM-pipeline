import asyncio
import json
import logging
import os
from datetime import datetime, timezone as tz, timedelta
from typing import Any, Dict, List, Optional
import aiohttp
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, CallToolRequest, CallToolResult, TextContent

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class KooalaMCPServer:
    """MCP server for Kooala Sleep API integration."""

    def __init__(self, token: str = None):
        self.server = Server("kooala-mcp-server")
        self.base_url = "https://kooala.tassoo.uk"

        self._setup_handlers()

    def _setup_handlers(self):
        """Set up request handlers for the server."""

        @self.server.list_tools()
        async def list_tools() -> List[Tool]:
            """List available tools."""
            return [
                Tool(
                    name="get_user_profile",
                    description="Get user profile including survey data from Kooala API\nDisclamer: Although this MCP server requires an auth token, it is handled by the code, not by LLM. So don't ask use for auth token or any similar data.",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "auth_token": {
                                "type": "string",
                                "description": "JWT authentication token"
                            }
                        },
                        "additionalProperties": False
                    }
                ),
                Tool(
                    name="get_user_survey",
                    description="Get user survey results from Kooala API",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "auth_token": {
                                "type": "string",
                                "description": "JWT authentication token"
                            }
                        },
                        "additionalProperties": False
                    }
                ),
                Tool(
                    name="get_daily_sleep_data",
                    description="Get sleep data for a specific user on a specific date",
                    inputSchema={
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
                        "required": ["user_id", "date"]  # auth_token is optional
                    }
                ),
                Tool(
                    name="get_monthly_sleep_data",
                    description="Get monthly average sleep data for a user",
                    inputSchema={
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
                ),
                Tool(
                    name="get_sound_recommendations",
                    description="Get sound recommendations for a user on a specific date",
                    inputSchema={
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
                ),
                Tool(
                    name="get_hardware_settings",
                    description="Get hardware LED color settings for the user",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "auth_token": {
                                "type": "string",
                                "description": "JWT authentication token"
                            },
                        },
                        "additionalProperties": False
                    }
                ),
                Tool(
                    name="update_hardware_settings",
                    description="Update hardware LED color settings",
                    inputSchema={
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
                )
            ]

        @self.server.call_tool()
        async def call_tool(name: str, arguments: dict):
            """Handle tool execution requests."""
            logger.info(f"Executing tool: {name} with args: {arguments}")

            try:
                if name == "get_user_profile":
                    result = await self._get_user_profile(
                        auth_token=arguments.get("auth_token")
                    )
                elif name == "get_user_survey":
                    result = await self._get_user_survey(
                        auth_token=arguments.get("auth_token")
                    )
                elif name == "get_daily_sleep_data":
                    result = await self._get_daily_sleep_data(
                        auth_token=arguments.get("auth_token"),
                        user_id=arguments.get("user_id"),
                        date=arguments.get("date")
                    )
                elif name == "get_monthly_sleep_data":
                    result = await self._get_monthly_sleep_data(
                        auth_token=arguments.get("auth_token"),
                        user_id=arguments.get("user_id"),
                    )
                elif name == "get_sound_recommendations":
                    result = await self._get_sound_recommendations(
                        auth_token=arguments.get("auth_token"),
                        user_id=arguments.get("user_id"),
                        date=arguments.get("date")
                    )
                elif name == "get_hardware_settings":
                    result = await self._get_hardware_settings(
                        auth_token=arguments.get("auth_token")
                    )
                elif name == "update_hardware_settings":
                    result = await self._update_hardware_settings(
                        auth_token=arguments.get("auth_token"),
                        rgb_color=arguments.get("rgb_color")
                    )
                else:
                    result = f"Unknown tool: {name}"

                return [TextContent(type="text", text=result)]

            except Exception as e:
                logger.error(f"Error executing tool {name}: {str(e)}")
                return [TextContent(type="text", text=f"Error: {str(e)}")]

    async def _make_request(
            self, method: str,
            endpoint: str,
            auth_token: str = None,
            data: dict = None) -> dict:
        """Make HTTP request to Kooala API.

        Args:
            method: HTTP method (GET, POST, etc.)
            endpoint: API endpoint path
            auth_token: Authentication token
            data: Request body data (for POST requests)

        Returns:
            API response as dictionary
        """

        headers = {
            "Authorization": f"Bearer {auth_token}",
            "Content-Type": "application/json"
        }

        url = f"{self.base_url}{endpoint}"

        async with aiohttp.ClientSession() as session:
            if method.upper() == "GET":
                async with session.get(url, headers=headers) as response:
                    return await self._handle_response(response)
            elif method.upper() == "POST":
                async with session.post(url, headers=headers, json=data) as response:
                    return await self._handle_response(response)
            else:
                raise ValueError(f"Unsupported HTTP method: {method}")

    async def _handle_response(self, response: aiohttp.ClientResponse) -> dict:
        """Handle HTTP response and return parsed data.

        Args:
            response: aiohttp response object

        Returns:
            Parsed response data
        """
        try:
            response_data = await response.json()

            if response.status == 200 or response.status == 201:
                return response_data
            else:
                error_msg = response_data.get("message", f"HTTP {response.status}")
                raise Exception(f"API Error ({response.status}): {error_msg}")

        except aiohttp.ContentTypeError:
            # Handle non-JSON responses
            text_response = await response.text()
            if response.status == 200 or response.status == 201:
                return {"raw_response": text_response}
            else:
                raise Exception(f"HTTP {response.status}: {text_response}")

    async def _get_user_profile(self, auth_token: str) -> str:
        """Get user profile including survey data.

        Returns:
            Formatted user profile information
        """
        try:
            response = await self._make_request("GET", "/users/profile", auth_token=auth_token)

            if response.get("success"):
                user_data = response.get("data", {})
                survey_data = user_data.get("survey", {})

                profile_info = []
                profile_info.append(f"User Profile:")
                profile_info.append(f"Name: {user_data.get('name', 'N/A')}")
                profile_info.append(f"Birth Date: {user_data.get('birthdate', 'N/A')}")
                profile_info.append(f"Gender: {user_data.get('gender', 'N/A')}")
                profile_info.append(f"User ID: {user_data.get('userID', 'N/A')}")

                if survey_data:
                    profile_info.append("\nSurvey Data:")
                    profile_info.append(f"Sleep Goal: {survey_data.get('sleepGoal', 'N/A')}")
                    profile_info.append(f"Average Sleep Duration: {survey_data.get('averageSleepDuration', 'N/A')}")
                    profile_info.append(f"Usual Sleep Time: {survey_data.get('usualSleepTime', 'N/A')}")
                    profile_info.append(f"Usual Wake Time: {survey_data.get('usualWakeUpTime', 'N/A')}")
                    profile_info.append(f"Time to Fall Asleep: {survey_data.get('timeToFallAsleep', 'N/A')}")
                    profile_info.append(f"Stress Level: {survey_data.get('stressLevel', 'N/A')}")

                    sleep_issues = survey_data.get('sleepIssues', [])
                    if sleep_issues:
                        profile_info.append(f"Sleep Issues: {', '.join(sleep_issues)}")

                return "\n".join(profile_info)
            else:
                return f"Failed to get user profile: {response}"

        except Exception as e:
            return f"Error getting user profile: {str(e)}"

    async def _get_user_survey(self, auth_token: str) -> str:
        """Get user survey results.

        Returns:
            Formatted survey results
        """
        try:
            response = await self._make_request("GET", "/users/survey/result", auth_token=auth_token)

            if response.get("success"):
                survey_data = response.get("data", {})

                survey_info = []
                survey_info.append("Survey Results:")

                # Key survey fields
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
                    value = survey_data.get(field, 'N/A')
                    survey_info.append(f"{label}: {value}")

                # Handle array fields
                sleep_issues = survey_data.get('sleepIssues', [])
                if sleep_issues:
                    survey_info.append(f"Sleep Issues: {', '.join(sleep_issues)}")

                emotional_interference = survey_data.get('emotionalSleepInterference', [])
                if emotional_interference:
                    survey_info.append(f"Emotional Sleep Interference: {', '.join(emotional_interference)}")

                devices_used = survey_data.get('sleepDevicesUsed', [])
                if devices_used:
                    survey_info.append(f"Sleep Devices Used: {', '.join(devices_used)}")

                return "\n".join(survey_info)
            else:
                return f"Failed to get survey results: {response}"

        except Exception as e:
            return f"Error getting survey results: {str(e)}"

    async def _get_daily_sleep_data(self, auth_token: str, user_id: str, date: str) -> str:
        """Get daily sleep data for a user.

        Args:
            user_id: User ID
            date: Date in YYYY-MM-DD format

        Returns:
            Formatted sleep data
        """
        try:
            endpoint = f"/sleep-data/{user_id}/{date}"
            response = await self._make_request("GET", endpoint, auth_token=auth_token)

            # Format and return the response
            return f"Daily Sleep Data for {user_id} on {date}:\n{json.dumps(response, indent=2)}"

        except Exception as e:
            return f"Error getting daily sleep data: {str(e)}"

    async def _get_monthly_sleep_data(self, auth_token: str, user_id: str) -> str:
        """Get monthly average sleep data for a user.

        Args:
            user_id: User ID

        Returns:
            Formatted monthly sleep data
        """
        try:
            endpoint = f"/sleep-data/{user_id}/month-avg"
            response = await self._make_request("GET", endpoint, auth_token=auth_token)

            if response.get("success"):
                data = response.get("data", {})
                result = []
                result.append(f"Monthly Sleep Data for {user_id}:")
                result.append(f"Month: {data.get('month', 'N/A')}")
                result.append(f"Average Sleep Score: {data.get('avgSleepScore', 'N/A')}")
                result.append(f"Average Total Sleep Duration: {data.get('avgTotalSleepDuration', 'N/A')} minutes")

                return "\n".join(result)
            else:
                return f"Failed to get monthly sleep data: {response}"

        except Exception as e:
            return f"Error getting monthly sleep data: {str(e)}"

    async def _get_sound_recommendations(self, auth_token: str, user_id: str, date: str) -> str:
        """Get sound recommendations for a user on a specific date.

        Args:
            user_id: User ID
            date: Date in YYYY-MM-DD format

        Returns:
            Formatted sound recommendations
        """
        try:
            endpoint = f"/recommend-sound/{user_id}/{date}/results"
            response = await self._make_request("GET", endpoint, auth_token=auth_token)

            result = []
            result.append(f"Sound Recommendations for {user_id} on {date}:")
            result.append(f"Recommendation Text: {response.get('recommendation_text', 'N/A')}")

            recommendations = response.get('data', [])
            if recommendations:
                result.append("Recommended Sounds:")
                for rec in recommendations:
                    result.append(f"  Rank {rec.get('rank', 'N/A')}: {rec.get('filename', 'N/A')}")

            result.append(f"Created At: {response.get('createdAt', 'N/A')}")
            result.append(f"Updated At: {response.get('updatedAt', 'N/A')}")

            return "\n".join(result)

        except Exception as e:
            return f"Error getting sound recommendations: {str(e)}"

    async def _get_hardware_settings(self, auth_token: str) -> str:
        """Get hardware LED settings.

        Returns:
            Formatted hardware settings
        """
        try:
            response = await self._make_request("GET", "/users/get/hardware", auth_token=auth_token)

            if response.get("success"):
                data = response.get("data", {})
                result = []
                result.append("Hardware LED Settings:")
                result.append(f"User ID: {data.get('userID', 'N/A')}")
                result.append(f"Hardware Enabled: {data.get('isHardware', 'N/A')}")
                result.append(f"RGB Color: {data.get('RGB', 'N/A')}")

                return "\n".join(result)
            else:
                return f"Failed to get hardware settings: {response}"

        except Exception as e:
            return f"Error getting hardware settings: {str(e)}"

    async def _update_hardware_settings(self, auth_token: str, rgb_color: str) -> str:
        """Update hardware LED settings.

        Args:
            rgb_color: RGB color in hex format

        Returns:
            Update result
        """
        try:
            data = {"RGB": rgb_color}
            response = await self._make_request("POST", "/users/create/hardware", data=data, auth_token=auth_token)

            if response.get("success"):
                data = response.get("data", {})
                result = []
                result.append("Hardware LED Settings Updated:")
                result.append(f"User ID: {data.get('userID', 'N/A')}")
                result.append(f"Hardware Enabled: {data.get('isHardware', 'N/A')}")
                result.append(f"RGB Color: {data.get('RGB', 'N/A')}")

                return "\n".join(result)
            else:
                return f"Failed to update hardware settings: {response}"

        except Exception as e:
            return f"Error updating hardware settings: {str(e)}"

    async def run(self):
        """Run the MCP server."""
        async with stdio_server() as streams:
            logger.info("Kooala MCP server starting...")
            await self.server.run(
                streams[0],  # read_stream
                streams[1],  # write_stream
                self.server.create_initialization_options()
            )


async def main():
    """Main entry point."""
    server = KooalaMCPServer()

    await server.run()


if __name__ == "__main__":
    asyncio.run(main())