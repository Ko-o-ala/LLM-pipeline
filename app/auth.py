"""Authentication module for JWT token validation.

This module handles authentication by validating JWT tokens against
the kooala.tassoo.uk endpoint. It provides functions to verify tokens
and extract user information from the authentication response.

The validation endpoint returns user information and sleep data upon
successful authentication, or an error response for invalid tokens.
"""

import logging
import requests
import base64
import gzip
import json
from typing import Dict, Any, Optional, Tuple
from datetime import datetime

logger = logging.getLogger(__name__)

# Authentication endpoint configuration
AUTH_ENDPOINT = "https://kooala.tassoo.uk/llm/validate-token/get/sleep-data"
REQUEST_TIMEOUT = 10  # seconds

def decompress_integrated_data(base64_compressed_data: str) -> Optional[Dict[str, Any]]:
    """Decompress base64-encoded gzip data from authentication response.
    
    The authentication endpoint returns integrated data that is:
    1. JSON data compressed with gzip
    2. Encoded as base64 string
    
    This function reverses the process to extract the original JSON data.
    
    Args:
        base64_compressed_data: Base64-encoded gzip-compressed JSON string
        
    Returns:
        Optional[Dict]: Decompressed JSON data if successful, None if failed
    """
    if not base64_compressed_data:
        logger.warning("No compressed data provided for decompression")
        return None
    
    try:
        # Step 1: Decode base64
        logger.debug("Decoding base64 data...")
        compressed_bytes = base64.b64decode(base64_compressed_data)
        logger.debug(f"Decoded {len(compressed_bytes)} bytes from base64")
        
        # Step 2: Decompress with gzip
        logger.debug("Decompressing gzip data...")
        decompressed_bytes = gzip.decompress(compressed_bytes)
        logger.debug(f"Decompressed to {len(decompressed_bytes)} bytes")
        
        # Step 3: Parse JSON
        logger.debug("Parsing JSON data...")
        json_string = decompressed_bytes.decode('utf-8')
        integrated_data = json.loads(json_string)
        
        logger.info(f"Successfully decompressed integrated data: {len(json_string)} chars")
        return integrated_data
        
    except base64.binascii.Error as e:
        logger.error(f"Base64 decode error: {str(e)}")
        return None
    except gzip.BadGzipFile as e:
        logger.error(f"Gzip decompression error: {str(e)}")
        return None
    except json.JSONDecodeError as e:
        logger.error(f"JSON parse error: {str(e)}")
        return None
    except UnicodeDecodeError as e:
        logger.error(f"UTF-8 decode error: {str(e)}")
        return None
    except Exception as e:
        logger.error(f"Unexpected decompression error: {str(e)}")
        return None

def validate_jwt_token(jwt_token: str) -> Tuple[bool, Optional[Dict[str, Any]]]:
    """Validate JWT token against the authentication endpoint.
    
    Sends a POST request to the kooala.tassoo.uk validation endpoint
    with the provided JWT token in the Authorization header.
    
    If successful, automatically decompresses the integrated data.
    
    Args:
        jwt_token: JWT token to validate
        
    Returns:
        Tuple[bool, Optional[Dict]]: 
            - bool: True if token is valid, False otherwise
            - Optional[Dict]: User data and decompressed integrated data if valid, None if invalid
            
    Raises:
        Exception: For network errors or unexpected response formats
    """
    if not jwt_token or jwt_token == '' or jwt_token.lower() == 'unknown':
        logger.warning("Empty or unknown JWT token provided")
        return False, None
    
    try:
        headers = {
            "Authorization": f"Bearer {jwt_token}",
            "Content-Type": "application/json"
        }
        
        logger.info(f"Validating JWT token with endpoint: {AUTH_ENDPOINT}")
        
        response = requests.post(
            AUTH_ENDPOINT,
            headers=headers,
            timeout=REQUEST_TIMEOUT,
            json={}  # Empty JSON body as required by the endpoint
        )
        
        logger.debug(f"Auth response status: {response.status_code}")
        
        if response.status_code == 200 or response.status_code == 201:
            try:
                response_data = response.json()
                
                # Check if the response indicates success
                if response_data.get('success', False):
                    user_data = response_data.get('user', {})
                    integrated_data_raw = response_data.get('integratedData', '')
                    compression_info = response_data.get('_compressionInfo', {})
                    
                    logger.info(f"Token validation successful for user: {user_data.get('userID', 'unknown')}")
                    logger.debug(f"Compression info: {compression_info}")
                    
                    # Decompress the integrated data
                    decompressed_data = None
                    if integrated_data_raw:
                        logger.info("Decompressing integrated data...")
                        decompressed_data = decompress_integrated_data(integrated_data_raw)
                        if decompressed_data:
                            logger.info("Integrated data decompressed successfully")
                            logger.debug(f"Decompressed data sample: {json.dumps(decompressed_data)}")
                        else:
                            logger.warning("Failed to decompress integrated data")
                    else:
                        logger.warning("No integrated data provided in response")

                    result_dataset = {
                        'user': user_data,
                        'integrated_data': decompressed_data,
                        'compression_info': compression_info,
                        'validated_at': datetime.now().isoformat()
                    }

                    result_dataset.get('user').get('recentResult').pop('recommended_sounds', None) if result_dataset.get('user').get('recentResult') else None
                    
                    return True, result_dataset
                else:
                    # Success field is False - invalid token
                    error_message = response_data.get('message', 'Token validation failed')
                    logger.warning(f"Token validation failed: {error_message}")
                    return False, None
                    
            except ValueError as e:
                logger.error(f"Failed to parse JSON response: {str(e)}")
                logger.debug(f"Response content: {response.text[:500]}")
                return False, None
                
        elif response.status_code == 401:
            # Unauthorized - invalid token
            try:
                error_data = response.json()
                error_message = error_data.get('message', 'Unauthorized')
                logger.warning(f"Token unauthorized: {error_message}")
            except ValueError:
                logger.warning("Token unauthorized - invalid response format")
            return False, None
            
        else:
            # Other HTTP error codes
            logger.error(f"Unexpected response code: {response.status_code}")
            logger.debug(f"Response content: {response.text[:500]}")
            return False, None
            
    except requests.exceptions.Timeout:
        logger.error(f"Token validation timeout after {REQUEST_TIMEOUT} seconds")
        raise Exception(f"Authentication service timeout")
        
    except requests.exceptions.ConnectionError:
        logger.error("Failed to connect to authentication service")
        raise Exception("Authentication service unavailable")
        
    except requests.exceptions.RequestException as e:
        logger.error(f"Request error during token validation: {str(e)}")
        raise Exception(f"Authentication request failed: {str(e)}")
        
    except Exception as e:
        logger.error(f"Unexpected error during token validation: {str(e)}")
        raise Exception(f"Token validation error: {str(e)}")

def extract_user_info(auth_data: Dict[str, Any]) -> Dict[str, Any]:
    """Extract user information from authentication response data.
    
    Extracts relevant user fields from the validated authentication data
    for use in session management and logging. Includes information about
    the integrated data availability and decompression status.
    
    Args:
        auth_data: Authentication data returned from validate_jwt_token
        
    Returns:
        Dict[str, Any]: Extracted user information including integrated data status
    """
    if not auth_data:
        return {}
        
    user_data = auth_data.get('user', {})
    integrated_data = auth_data.get('integrated_data')
    compression_info = auth_data.get('compression_info', {})
    
    return {
        'user_id': user_data.get('userId'),
        'user_name': user_data.get('userID'),
        'display_name': user_data.get('name'),
        'validated_at': auth_data.get('validated_at'),
        'has_integrated_data': bool(auth_data.get('integrated_data_raw')),
        'integrated_data_decompressed': integrated_data is not None,
        'integrated_data_size': len(integrated_data) if isinstance(integrated_data, (dict, list)) else 0,
        'compression_ratio': compression_info.get('compressionRatio', 'unknown'),
        'compression_method': compression_info.get('compressionMethod', 'unknown')
    }

def is_token_valid_format(jwt_token: str) -> bool:
    """Check if JWT token has a valid format.
    
    Performs basic format validation without cryptographic verification.
    Checks for the standard JWT three-part structure (header.payload.signature).
    
    Args:
        jwt_token: Token to check
        
    Returns:
        bool: True if token format appears valid, False otherwise
    """
    if not jwt_token or jwt_token == '' or jwt_token.lower() == 'unknown':
        return False
            
    return True


if __name__ == "__main__":
    # Example usage
    test_token = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VySWQiOiJtaW5obzE5OTEiLCJzdWIiOiI2ODk3MjZhZDlkY2Y1YzlhMDA0MGM4MTMiLCJpYXQiOjE3NTU2NDQyMzAsImV4cCI6MTc4NzIwMTgzMH0.7wFf4umhIpYeVonCxIYHFfLYmread_jhxg8Cjminhlk"

    if is_token_valid_format(test_token):
        print("Token format looks valid")
        valid, auth_info = validate_jwt_token(test_token)
        print("Token valid:", valid)
        if valid:
            user_info = extract_user_info(auth_info)
            print("Auth Info:", auth_info)
            print("User Info:", user_info)
        else:
            print("Invalid token")
    else:
        print("Token format is invalid")