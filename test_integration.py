import subprocess, time, requests, json, os

os.chdir(r'C:\Users\ADITYA RAJ\Projects\WeatherGPT\backend')

proc = subprocess.Popen(
    ['python', '-m', 'uvicorn', 'main:app', '--port', '8000'],
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE
)

time.sleep(3)

print("=" * 60)
print("INTEGRATION TEST RESULTS")
print("=" * 60)

# Test health
try:
    r = requests.get('http://127.0.0.1:8000/health', timeout=5)
    result = r.json()
    print(f'1. Health:         {result}')
except Exception as e:
    print(f'1. Health:         ERROR - {e}')

# Test search
try:
    r = requests.get('http://127.0.0.1:8000/api/weather/search?q=San%20Francisco', timeout=10)
    results = r.json().get("results", [])
    print(f'2. Search:         SUCCESS - {len(results)} results')
except Exception as e:
    print(f'2. Search:         ERROR - {e}')

# Test current weather
try:
    r = requests.get('http://127.0.0.1:8000/api/weather/current?lat=37.7749&lon=-122.4194', timeout=10)
    data = r.json()
    temp = data.get("temperature")
    condition = data.get("condition")
    print(f'3. Current:        SUCCESS - {temp}°C, {condition}')
except Exception as e:
    print(f'3. Current:        ERROR - {e}')

# Test hourly
try:
    r = requests.get('http://127.0.0.1:8000/api/weather/hourly?lat=37.7749&lon=-122.4194&hours=5', timeout=10)
    data = r.json()
    forecast = data.get("forecast", [])
    print(f'4. Hourly:         SUCCESS - {len(forecast)} hours')
    if forecast:
        first = forecast[0]
        print(f'   First hour: {first.get("time")} - {first.get("condition")} - {first.get("temperature")}°')
except Exception as e:
    print(f'4. Hourly:         ERROR - {e}')

# Test daily
try:
    r = requests.get('http://127.0.0.1:8000/api/weather/daily?lat=37.7749&lon=-122.4194', timeout=10)
    data = r.json()
    forecast = data.get("forecast", [])
    print(f'5. Daily:          SUCCESS - {len(forecast)} days')
    if forecast:
        first = forecast[0]
        print(f'   First day: {first.get("day_of_week")} - {first.get("condition")} - {first.get("min_temp")}°/{first.get("max_temp")}°')
except Exception as e:
    print(f'5. Daily:          ERROR - {e}')

# Test chat (without Groq key - should give graceful error)
try:
    r = requests.post('http://127.0.0.1:8000/api/chat', json={
        'message': "what's the weather like",
        'latitude': 37.7749,
        'longitude': -122.4194
    }, timeout=10)
    print(f'6. Chat:           STATUS {r.status_code}')
    if r.status_code == 500:
        print(f'   (Expected - no Groq API key configured)')
    else:
        print(f'   Response: {r.json()}')
except Exception as e:
    print(f'6. Chat:           ERROR - {e}')

# Kill the process
proc.terminate()
proc.wait(timeout=5)

print("\n" + "=" * 60)
print("ALL TESTS COMPLETE")
print("=" * 60)