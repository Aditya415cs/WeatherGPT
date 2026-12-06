import subprocess, time, requests, os

os.chdir(r'C:\Users\ADITYA RAJ\Projects\WeatherGPT\backend')

proc = subprocess.Popen(
    ['python', '-m', 'uvicorn', 'main:app', '--port', '8000'],
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE
)

time.sleep(3)

results = {}
try:
    r = requests.get('http://127.0.0.1:8000/health', timeout=5)
    results['health'] = r.json()
except Exception as e:
    results['health'] = f'Error: {e}'

try:
    r = requests.get('http://127.0.0.1:8000/api/weather/search?q=San%20Francisco', timeout=10)
    results['search'] = r.json()
except Exception as e:
    results['search'] = f'Error: {e}'

try:
    r = requests.get('http://127.0.0.1:8000/api/weather/current?lat=37.7749&lon=-122.4194', timeout=10)
    results['current'] = r.json()
except Exception as e:
    results['current'] = f'Error: {e}'

try:
    r = requests.get('http://127.0.0.1:8000/api/weather/hourly?lat=37.7749&lon=-122.4194&hours=5', timeout=10)
    results['hourly'] = r.json()
except Exception as e:
    results['hourly'] = f'Error: {e}'

try:
    r = requests.get('http://127.0.0.1:8000/api/weather/daily?lat=37.7749&lon=-122.4194', timeout=10)
    results['daily'] = r.json()
except Exception as e:
    results['daily'] = f'Error: {e}'

for key, value in results.items():
    print(f'{key}: {value}')

proc.terminate()
proc.wait(timeout=5)
print('Testing complete')