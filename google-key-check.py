#!/usr/bin/env python3
"""
Google Street View API Tester
Tests API key validity and rate limits with location brute-forcing
"""

import requests
import argparse
import time
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Dict, Tuple
import json
from dataclasses import dataclass
from datetime import datetime


@dataclass
class TestResult:
    """Stores test results for each request"""
    location: str
    status_code: int
    response_time: float
    success: bool
    error: str = ""
    api_status: str = ""


class StreetViewTester:
    def __init__(self, api_key: str, wordlist_file: str, max_requests: int):
        self.api_key = api_key.strip()
        self.wordlist_file = wordlist_file
        self.max_requests = max_requests
        self.base_url = "https://maps.googleapis.com/maps/api/streetview"
        
        # Validate API key format
        if not self.api_key.startswith('AIza'):
            print(f"[!] Warning: API key doesn't follow expected format 'AIza...'")
        
        self.results = {
            'successful': 0,
            'failed': 0,
            'total_time': 0,
            'detailed_results': []
        }
    
    def read_locations(self) -> List[str]:
        """Read location coordinates from wordlist file"""
        locations = []
        try:
            with open(self.wordlist_file, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith('#'):  # Skip comments
                        locations.append(line)
            
            if not locations:
                print(f"[!] No valid locations found in {self.wordlist_file}")
                sys.exit(1)
                
            print(f"[+] Loaded {len(locations)} locations from wordlist")
            return locations[:self.max_requests]  # Limit to max_requests
            
        except FileNotFoundError:
            print(f"[!] Wordlist file not found: {self.wordlist_file}")
            sys.exit(1)
        except Exception as e:
            print(f"[!] Error reading wordlist: {e}")
            sys.exit(1)
    
    def validate_location_format(self, location: str) -> bool:
        """Validate if location follows lat,lon format"""
        try:
            if ',' not in location:
                return False
            lat, lon = location.split(',')
            float(lat.strip())
            float(lon.strip())
            return True
        except:
            return False
    
    def build_url(self, location: str, size: str = "400x400", 
                  fov: int = 90, heading: int = 235, pitch: int = 10) -> str:
        """Build Street View API URL with parameters"""
        params = {
            'size': size,
            'location': location.strip(),
            'fov': fov,
            'heading': heading,
            'pitch': pitch,
            'key': self.api_key
        }
        
        # Build query string
        query_string = '&'.join([f"{k}={v}" for k, v in params.items()])
        return f"{self.base_url}?{query_string}"
    
    def send_request(self, location: str) -> TestResult:
        """Send a single request to Street View API"""
        start_time = time.time()
        
        if not self.validate_location_format(location):
            return TestResult(
                location=location,
                status_code=0,
                response_time=0,
                success=False,
                error="Invalid location format (expected: lat,lon)"
            )
        
        try:
            url = self.build_url(location)
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                'Accept': 'image/*,*/*'
            }
            
            response = requests.get(url, headers=headers, timeout=30)
            elapsed = time.time() - start_time
            
            # Check if response is an image (success) or JSON error
            if 'image' in response.headers.get('Content-Type', ''):
                api_status = 'OK'
                success = True
                error = ""
            else:
                # Try to parse error response
                try:
                    error_data = response.json()
                    api_status = error_data.get('status', 'UNKNOWN_ERROR')
                    error = error_data.get('error_message', 'Unknown error')
                except:
                    api_status = 'PARSE_ERROR'
                    error = 'Could not parse error response'
                success = False
            
            return TestResult(
                location=location,
                status_code=response.status_code,
                response_time=elapsed,
                success=success,
                error=error,
                api_status=api_status
            )
            
        except requests.exceptions.Timeout:
            return TestResult(
                location=location,
                status_code=0,
                response_time=time.time() - start_time,
                success=False,
                error="Request timeout"
            )
        except requests.exceptions.ConnectionError:
            return TestResult(
                location=location,
                status_code=0,
                response_time=time.time() - start_time,
                success=False,
                error="Connection error"
            )
        except Exception as e:
            return TestResult(
                location=location,
                status_code=0,
                response_time=time.time() - start_time,
                success=False,
                error=str(e)
            )
    
    def run_sequential_test(self, locations: List[str]) -> None:
        """Run tests sequentially with intelligent delay"""
        print(f"\n[+] Starting sequential test with {len(locations)} requests...")
        print("[!] Using intelligent rate limiting to avoid bans\n")
        
        for i, location in enumerate(locations, 1):
            print(f"[{i}/{len(locations)}] Testing: {location}", end="\r")
            
            result = self.send_request(location)
            self.results['detailed_results'].append(result)
            
            if result.success:
                self.results['successful'] += 1
                status_indicator = "✓"
            else:
                self.results['failed'] += 1
                status_indicator = "✗"
            
            # Detailed output for each request
            print(f"[{i}/{len(locations)}] {status_indicator} {location} - "
                  f"Status: {result.status_code or 'N/A'} - "
                  f"Time: {result.response_time:.2f}s")
            
            if result.error:
                print(f"    Error: {result.error}")
            
            # Intelligent delay based on response
            if result.status_code == 429:  # Too Many Requests
                print(f"[!] Rate limit hit! Waiting 10 seconds...")
                time.sleep(10)
            elif result.success:
                time.sleep(0.5)  # Normal delay for successful requests
            else:
                time.sleep(1)  # Longer delay for failed requests
    
    def run_concurrent_test(self, locations: List[str], max_workers: int = 5) -> None:
        """Run tests concurrently with thread pooling"""
        print(f"\n[+] Starting concurrent test with {len(locations)} requests...")
        print(f"[+] Using {max_workers} concurrent workers\n")
        
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_location = {
                executor.submit(self.send_request, loc): loc 
                for loc in locations
            }
            
            for i, future in enumerate(as_completed(future_to_location), 1):
                location = future_to_location[future]
                try:
                    result = future.result()
                    
                    self.results['detailed_results'].append(result)
                    
                    if result.success:
                        self.results['successful'] += 1
                        status_indicator = "✓"
                    else:
                        self.results['failed'] += 1
                        status_indicator = "✗"
                    
                    print(f"[{i}/{len(locations)}] {status_indicator} {location} - "
                          f"Status: {result.status_code or 'N/A'} - "
                          f"Time: {result.response_time:.2f}s")
                    
                except Exception as e:
                    print(f"[{i}/{len(locations)}] ✗ {location} - Exception: {e}")
                    self.results['failed'] += 1
    
    def generate_report(self, start_time: float) -> None:
        """Generate comprehensive test report"""
        total_time = time.time() - start_time
        
        print(f"\n{'='*60}")
        print("GOOGLE STREET VIEW API TEST REPORT")
        print(f"{'='*60}")
        print(f"Test completed at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"Total execution time: {total_time:.2f} seconds")
        print(f"API Key used: {self.api_key[:10]}...{self.api_key[-6:]}")
        print(f"\n📊 Summary:")
        print(f"   Total requests: {self.results['successful'] + self.results['failed']}")
        print(f"   Successful: {self.results['successful']}")
        print(f"   Failed: {self.results['failed']}")
        print(f"   Success rate: {(self.results['successful']/(self.results['successful']+self.results['failed'])*100):.1f}%")
        
        # Show error breakdown
        if self.results['failed'] > 0:
            print(f"\n🔍 Error Breakdown:")
            error_counts = {}
            for result in self.results['detailed_results']:
                if not result.success:
                    error_key = result.error or f"HTTP {result.status_code}"
                    error_counts[error_key] = error_counts.get(error_key, 0) + 1
            
            for error, count in sorted(error_counts.items(), key=lambda x: x[1], reverse=True):
                print(f"   {error}: {count} times")
        
        # Show successful locations
        if self.results['successful'] > 0:
            print(f"\n📍 Successful Locations (first 5):")
            successful_locs = [r.location for r in self.results['detailed_results'] if r.success]
            for loc in successful_locs[:5]:
                print(f"   • {loc}")
            if len(successful_locs) > 5:
                print(f"   ... and {len(successful_locs)-5} more")
        
        # Save results to file
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"streetview_test_{timestamp}.json"
        
        report_data = {
            'timestamp': datetime.now().isoformat(),
            'api_key': self.api_key,
            'total_requests': self.results['successful'] + self.results['failed'],
            'successful': self.results['successful'],
            'failed': self.results['failed'],
            'execution_time': total_time,
            'results': [
                {
                    'location': r.location,
                    'success': r.success,
                    'status_code': r.status_code,
                    'response_time': r.response_time,
                    'error': r.error,
                    'api_status': r.api_status
                }
                for r in self.results['detailed_results']
            ]
        }
        
        with open(filename, 'w') as f:
            json.dump(report_data, f, indent=2)
        
        print(f"\n📁 Detailed report saved to: {filename}")


def main():
    parser = argparse.ArgumentParser(
        description='Test Google Street View API with location brute-forcing',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s -k AIzaSyD... -w locations.txt -n 100
  %(prog)s -k AIzaSyD... -w coords.txt -n 50 -c 3
  
Wordlist format (locations.txt):
  # Each line should contain latitude,longitude
  40.720032,-73.988354
  34.052235,-118.243683
  51.507351,-0.127758
        """
    )
    
    parser.add_argument('-k', '--api-key', required=True,
                       help='Google Maps API key')
    parser.add_argument('-w', '--wordlist', required=True,
                       help='File containing location coordinates (lat,lon)')
    parser.add_argument('-n', '--max-requests', type=int, default=100,
                       help='Maximum number of requests to send (default: 100)')
    parser.add_argument('-c', '--concurrent', type=int, default=1,
                       help='Number of concurrent requests (default: 1, sequential)')
    parser.add_argument('--size', default='400x400',
                       help='Image size (default: 400x400)')
    
    args = parser.parse_args()
    
    # Initialize tester
    tester = StreetViewTester(args.api_key, args.wordlist, args.max_requests)
    
    # Read locations
    locations = tester.read_locations()
    
    print(f"[+] Starting Google Street View API Test")
    print(f"[+] Target URL: {tester.base_url}")
    print(f"[+] API Key: {args.api_key[:15]}...")
    print(f"[+] Max requests: {args.max_requests}")
    print(f"[+] Wordlist: {args.wordlist}")
    print(f"[+] Locations to test: {len(locations)}")
    
    start_time = time.time()
    
    # Run test
    if args.concurrent > 1:
        tester.run_concurrent_test(locations, max_workers=args.concurrent)
    else:
        tester.run_sequential_test(locations)
    
    # Generate report
    tester.generate_report(start_time)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n[!] Test interrupted by user")
        sys.exit(0)
    except Exception as e:
        print(f"\n[!] Unexpected error: {e}")
        sys.exit(1)
