#!/usr/bin/env python3

from flask import Flask, request, jsonify
from flask_cors import CORS
import os
import time
import subprocess
import socket
from werkzeug.utils import secure_filename
import logging

app = Flask(__name__)
CORS(app)  # Enable CORS for all routes

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

IMAGES_DIR = "/home/pi/fent_receiver/images"
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'bmp'}
CURRENT_IMAGE = "current_image.jpg"  # Single file for current image

# Create images directory if it doesn't exist
os.makedirs(IMAGES_DIR, exist_ok=True)

def allowed_file(filename):
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def get_lan_ip():
    """Find LAN IP address (works even if hostname resolves to 127.0.0.1)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # Doesn't need to be reachable; just forces OS to pick an interface
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        logger.info(f"Detected LAN IP: {ip}")
    except Exception as e:
        logger.warning(f"Could not detect LAN IP: {e}")
        ip = "127.0.0.1"
    finally:
        s.close()
    return ip

def get_device_info():
    """Helper to return consistent device identification info."""
    hostname = socket.gethostname()
    return {
        'name': f'Fent Reactor - {hostname}',
        'type': 'fent_receiver',
        'version': '1.0.0',
        'ip': get_lan_ip(),
        'hostname': hostname
    }

@app.route('/upload_image', methods=['POST'])
def receive_image():
    logger.info("Received image upload request")
    logger.info(f"Request headers: {dict(request.headers)}")
    logger.info(f"Request files: {list(request.files.keys())}")
    
    try:
        if 'image' not in request.files:
            logger.warning("No image file in request")
            return jsonify({
                'status': 'error', 
                'error': 'No image provided',
                **get_device_info()
            }), 400

        file = request.files['image']
        logger.info(f"Received file: {file.filename}")
        
        if file.filename == '':
            logger.warning("Empty filename")
            return jsonify({
                'status': 'error', 
                'error': 'No file selected',
                **get_device_info()
            }), 400

        if not allowed_file(file.filename):
            logger.warning(f"Invalid file type: {file.filename}")
            return jsonify({
                'status': 'error',
                'error': 'Invalid file type. Allowed: png, jpg, jpeg, gif, bmp',
                **get_device_info()
            }), 400

        # Save as single current image (overwrite)
        filepath = os.path.join(IMAGES_DIR, CURRENT_IMAGE)
        logger.info(f"Saving image to: {filepath}")
        file.save(filepath)
        
        # Verify file was saved
        if not os.path.exists(filepath):
            logger.error(f"File was not saved: {filepath}")
            return jsonify({
                'status': 'error',
                'error': 'Failed to save image',
                **get_device_info()
            }), 500
        
        file_size = os.path.getsize(filepath)
        logger.info(f"Image saved successfully. Size: {file_size} bytes")

        # Handle orientation from request (portrait or landscape)
        orientation = request.form.get('orientation', 'landscape')  # Default to landscape
        if orientation not in ['portrait', 'landscape']:
            orientation = 'landscape'
        logger.info(f"Requested orientation: {orientation}")

        # Display the image full screen
        display_success = False
        try:
            # Create a copy of the environment and set DISPLAY for X11 viewers
            viewer_env = os.environ.copy()
            viewer_env['DISPLAY'] = ':0'  # Target the local X display on HDMI
            viewer_env['XAUTHORITY'] = os.path.expanduser('~/.Xauthority')  # Ensure X11 auth

            # Apply rotation dynamically with xrandr
            rotation_cmd = ['xrandr', '--output', 'HDMI-1', '--rotate', 'normal' if orientation == 'landscape' else 'right']  # Adjust 'HDMI-1' if needed
            try:
                subprocess.run(rotation_cmd, check=True, env=viewer_env)
                logger.info(f"Applied {orientation} rotation with xrandr")
            except Exception as rot_error:
                logger.warning(f"Rotation failed: {str(rot_error)}")

            # Try different image viewers in order of preference
            viewers = [
                ['feh', '--fullscreen', '--hide-pointer', filepath],
                ['fim', '-a', filepath],
                ['display', '-fullscreen', filepath],
                ['fbi', '-d', '/dev/fb0', '-a', '-noverbose', filepath],
            ]
            
            for viewer_cmd in viewers:
                try:
                    # Kill previous instances of the viewer to avoid overlaps
                    subprocess.run(['pkill', viewer_cmd[0]], check=False)
                    
                    # Run fbi with sudo and TTY switch, others with viewer_env
                    if viewer_cmd[0] == 'fbi':
                        subprocess.run(['sudo', 'chvt', '1'], check=True)
                        cmd = ['sudo'] + viewer_cmd
                    else:
                        cmd = viewer_cmd
                    
                    # Run viewer asynchronously
                    p = subprocess.Popen(cmd, env=viewer_env)
                    # Wait briefly to check if it starts
                    time.sleep(1)
                    if p.poll() is not None:
                        raise subprocess.CalledProcessError(p.returncode, cmd)
                    logger.info(f"Image displayed successfully with {viewer_cmd[0]}")
                    display_success = True
                    if viewer_cmd[0] == 'fbi':
                        # Switch back to GUI after a delay
                        time.sleep(5)  # Adjust as needed
                        subprocess.run(['sudo', 'chvt', '7'], check=True)
                    break
                except Exception as e:
                    logger.warning(f"Viewer {viewer_cmd[0]} failed: {str(e)}")
                    continue
            
            if not display_success:
                logger.warning("Failed to display image with any viewer")
                
        except Exception as display_error:
            logger.error(f"Error displaying image: {display_error}")

        return jsonify({
            'status': 'ok',
            'message': 'Image received and displayed' if display_success else 'Image received but display failed',
            'filename': CURRENT_IMAGE,
            'file_size': file_size,
            'display_success': display_success,
            **get_device_info()
        })

    except Exception as e:
        logger.error(f"Unexpected error in upload_image: {e}")
        return jsonify({
            'status': 'error',
            'error': f'Internal server error: {str(e)}',
            **get_device_info()
        }), 500

@app.route('/status', methods=['GET'])
def status():
    try:
        device_info = get_device_info()
        
        # Add system status information
        disk_usage = os.statvfs(IMAGES_DIR)
        free_space = disk_usage.f_frsize * disk_usage.f_bavail
        
        # Count images in directory (should be 0 or 1)
        image_count = 1 if os.path.exists(os.path.join(IMAGES_DIR, CURRENT_IMAGE)) else 0
        
        status_info = {
            'status': 'ok',
            'uptime': time.time(),
            'images_dir': IMAGES_DIR,
            'image_count': image_count,
            'free_space_mb': round(free_space / (1024 * 1024), 2),
            **device_info
        }
        
        logger.info(f"Status request: {status_info}")
        return jsonify(status_info)
        
    except Exception as e:
        logger.error(f"Error in status endpoint: {e}")
        return jsonify({
            'status': 'error',
            'error': str(e),
            **get_device_info()
        }), 500

@app.route('/test', methods=['GET'])
def test():
    return jsonify({
        'status': 'ok',
        'message': 'Fent Receiver server is running',
        **get_device_info()
    })

@app.errorhandler(404)
def not_found(error):
    return jsonify({
        'status': 'error',
        'error': 'Endpoint not found',
        **get_device_info()
    }), 404

@app.errorhandler(500)
def internal_error(error):
    logger.error(f"Internal server error: {error}")
    return jsonify({
        'status': 'error',
        'error': 'Internal server error',
        **get_device_info()
    }), 500

if __name__ == '__main__':
    logger.info("Starting Fent Receiver server...")
    logger.info(f"Images will be saved to: {IMAGES_DIR}")
    
    # Check if required image viewer is available
    try:
        subprocess.run(['which', 'feh'], check=True, capture_output=True)
        logger.info("feh image viewer found")
    except subprocess.CalledProcessError:
        logger.warning("feh not found. Install with: sudo apt-get install feh")
    
    try:
        app.run(host='0.0.0.0', port=8080, debug=False)
    except Exception as e:
        logger.error(f"Failed to start server: {e}")
        raise
