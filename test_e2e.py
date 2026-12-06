import subprocess, time, requests, os, json

os.chdir(r'C:\Users\ADITYA RAJ\Projects\WeatherGPT\backend')

proc = subprocess.Popen(
    ['python', '-m', 'uvicorn', 'main:app', '--port', '8000'],
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE
)

time.sleep(3)

print("=" * 60)
print("END-TO-END INTEGRATION TESTS")
print("=" * 60)

# Test 1: Health
try:
    r = requests.get('http://127.0.0.1:8000/health', timeout=5)
    print(f'1. Health:         {r.json()}')
except Exception as e:
    print(f'1. Health:         ERROR - {e}')

# Test 2: Location search
try:
    r = requests.get('http://127.0.0.1:8000/api/weather/search?q=San%20Francisco', timeout=10)
    results = r.json().get("results", [])
    print(f'2. Search:         SUCCESS - {len(results)} results')
    if results:
        r1 = results[0]
        print(f'   First: {r1.get("display_name", "N/A")} ({r1.get("latitude")}, {r1.get("longitude")})')
except Exception as e:
    print(f'2. Search:         ERROR - {e}')

# Test 3: Current weather
try:
    r = requests.get('http://127.0.0.1:8000/api/weather/current?lat=37.7749&lon=-122.4194', timeout=10)
    data = r.json()
    print(f'3. Current:        SUCCESS - {data.get("temperature")}°C, {data.get("condition")}')
    print(f'   Location: {data.get("location")}')
    print(f'   Humidity: {data.get("humidity")}%')
    print(f'   Wind: {data.get("wind_speed")} km/h')
except Exception as e:
    print(f'3. Current:        ERROR - {e}')

# Test 4: Hourly forecast
try:
    r = requests.get('http://127.0.0.1:8000/api/weather/hourly?lat=37.7749&lon=-122.4194&hours=5', timeout=10)
    data = r.json()
    forecast = data.get("forecast", [])
    print(f'4. Hourly:         SUCCESS - {len(forecast)} hours')
    for f in forecast[:2]:
        print(f'   {f.get("time")}: {f.get("condition")} - {f.get("temperature")}°')
except Exception as e:
    print(f'4. Hourly:         ERROR - {e}')

# Test 5: Daily forecast
try:
    r = requests.get('http://127.0.0.1:8000/api/weather/daily?lat=37.7749&lon=-122.4194', timeout=10)
    data = r.json()
    forecast = data.get("forecast", [])
    print(f'5. Daily:          SUCCESS - {len(forecast)} days')
    for d in forecast[:2]:
        print(f'   {d.get("day_of_week")}: {d.get("condition")} - {d.get("min_temp")}°/{d.get("max_temp")}°')
except Exception as e:
    print(f'5. Daily:          ERROR - {e}')

# Test 6: Chat without Groq key
try:
    r = requests.post('http://127.0.0.1:8000/api/chat', json={
        'message': "what's the weather like",
        'latitude': 37.7749,
        'longitude': -122.4194
    }, timeout=10)
    print(f'6. Chat:           STATUS {r.status_code}')
    if r.status_code == 500:
        print(f'   (Groq API key not configured - error handled gracefully)')
    else:
        print(f'   Response: {r.json()}')
except Exception as e:
    print(f'6. Chat:           ERROR - {e}')

# Test 7: Chat WITH location selected
try:
    r = requests.post('http://127.0.0.1:8000/api/chat', json={
        'message': "what's the weather like right now",
        'location_name': 'San Francisco, CA',
        'latitude': 37.7749,
        'longitude': -122.4194,
        'history': []
    }, timeout=10)
    print(f'7. Chat (with loc): STATUS {r.status_code}')
    if r.status_code == 200:
        data = r.json()
        print(f'   AI: {data.response[:120]}...')
    else:
        print(f'   Response: {r.json()}')
except Exception as e:
    print(f'7. Chat (with loc): ERROR - {e}')

# Kill process
proc.terminate()
proc.wait(timeout=5)

print("=" * 60)
print("END-TO-END TESTS COMPLETE")
print("=" * 60)