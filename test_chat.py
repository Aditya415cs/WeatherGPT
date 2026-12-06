import subprocess, time, requests, os

os.chdir(r'C:\Users\ADITYA RAJ\Projects\WeatherGPT\backend')

proc = subprocess.Popen(
    ['python', '-m', 'uvicorn', 'main:app', '--port', '8000'],
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE
)

time.sleep(3)

# Test health
try:
    r = requests.get('http://127.0.0.1:8000/health', timeout=5)
    print('1. Health:', r.json())
except Exception as e:
    print('1. Health error:', e)

# Test search
try:
    r = requests.get('http://127.0.0.1:8000/api/weather/search?q=San%20Francisco', timeout=10)
    print('2. Search:', r.json())
except Exception as e:
    print('2. Search error:', e)

# Test current weather
try:
    r = requests.get('http://127.0.0.1:8000/api/weather/current?lat=37.7749&lon=-122.4194', timeout=10)
    print('3. Current:', r.json())
except Exception as e:
    print('3. Current error:', e)

# Test chat endpoint (without Groq key - should error gracefully)
try:
    r = requests.post('http://127.0.0.1:8000/api/chat', json={
        'message': "what's the weather like",
        'latitude': 37.7749,
        'longitude': -122.4194
    }, timeout=10)
    print('4. Chat (no key):', r.status_code, r.json())
except Exception as e:
    print('4. Chat error:', e)

# Kill the process
proc.terminate()
proc.wait(timeout=5)
print('Done')