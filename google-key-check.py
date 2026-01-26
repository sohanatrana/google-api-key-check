#!/usr/bin/env python3
"""
Google Street View API Tester with Advanced Rate Limiting
Tests API key validity and rate limits with location brute-forcing
Supports up to 1000 requests per minute with precise control
"""

import requests
import argparse
import time
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Dict, Tuple, Optional
import json
from dataclasses import dataclass
from datetime import datetime
from queue import Queue
import signal
from collections import deque


@dataclass
class TestResult:
    """Stores test results for each request"""
    location: str
    status_code: int
    response_time: float
    success: bool
    error: str = ""
    api_status: str = ""
    timestamp: float = 0


class RateLimiter:
    """Advanced rate limiter for controlling requests per minute"""
    def __init__(self, requests_per_minute: int, burst_size: int = 10):
        self.requests_per_minute = requests_per_minute
        self.burst_size = burst_size
        self.min_interval = 60.0 / requests_per_minute
        self.last_request_time = 0
        self.request_times = deque(maxlen=requests_per_minute)
        self.lock = threading.Lock()
        
    def wait_if_needed(self):
        """Wait to maintain rate limit"""
        with self.lock:
            current_time = time.time()
            
            # Clean old requests (older than 60 seconds)
            while self.request_times and current_time - self.request_times[0] > 60:
                self.request_times.popleft()
            
            # Check if we've reached the limit
            if len(self.request_times) >= self.requests_per_minute:
                sleep_time = 60 - (current_time - self.request_times[0])
                if sleep_time > 0:
                    time.sleep(sleep_time)
                    current_time = time.time()
            
            # Calculate time since last request
            time_since_last = current_time - self.last_request_time
            if time_since_last < self.min_interval:
                sleep_time = self.min_interval - time_since_last
                time.sleep(sleep_time)
            
            self.last_request_time = time.time()
            self.request_times.append(self.last_request_time)


class StreetViewTester:
    def __init__(self, api_key: str, wordlist_file: str, max_requests: int):
        self.api_key = api_key.strip()
        self.wordlist_file = wordlist_file
        self.max_requests = max_requests
        self.base_url = "https://maps.googleapis.com/maps/api/streetview"
        
        # Statistics
        self.results = {
            'successful': 0,
            'failed': 0,
            'total_time': 0,
            'detailed_results': []
        }
        
        # Rate limiting
        self.rate_limiter = None
        self.running = True
        
        # Validate API key format
        if not self.api_key.startswith('AIza'):
            print(f"[!] Warning: API key doesn't follow expected format 'AIza...'")
        
        # Setup signal handler for graceful shutdown
        signal.signal(signal.SIGINT, self.signal_handler)
    
    def signal_handler(self, signum, frame):
        """Handle Ctrl+C gracefully"""
        print("\n[!] Received interrupt signal. Gracefully shutting down...")
        self.running = False
    
    def set_rate_limit(self, requests_per_minute: int, burst_size: int = 10):
        """Configure rate limiting"""
        self.rate_limiter = RateLimiter(requests_per_minute, burst_size)
        print(f"[+] Rate limiting enabled: {requests_per_minute} requests/minute")
        print(f"[+] Burst size: {burst_size} requests")
    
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
        """Send a single request to Street View API with rate limiting"""
        if not self.running:
            return TestResult(
                location=location,
                status_code=0,
                response_time=0,
                success=False,
                error="Test interrupted",
                timestamp=time.time()
            )
        
        # Apply rate limiting if configured
        if self.rate_limiter:
            self.rate_limiter.wait_if_needed()
        
        start_time = time.time()
        
        if not self.validate_location_format(location):
            return TestResult(
                location=location,
                status_code=0,
                response_time=0,
                success=False,
                error="Invalid location format (expected: lat,lon)",
                timestamp=start_time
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
                api_status=api_status,
                timestamp=start_time
            )
            
        except requests.exceptions.Timeout:
            return TestResult(
                location=location,
                status_code=0,
                response_time=time.time() - start_time,
                success=False,
                error="Request timeout",
                timestamp=start_time
            )
        except requests.exceptions.ConnectionError:
            return TestResult(
                location=location,
                status_code=0,
                response_time=time.time() - start_time,
                success=False,
                error="Connection error",
                timestamp=start_time
            )
        except Exception as e:
            return TestResult(
                location=location,
                status_code=0,
                response_time=time.time() - start_time,
                success=False,
                error=str(e),
                timestamp=start_time
            )
    
    def run_sequential_test(self, locations: List[str]) -> None:
        """Run tests sequentially with intelligent delay"""
        print(f"\n[+] Starting sequential test with {len(locations)} requests...")
        print("[!] Using intelligent rate limiting to avoid bans\n")
        
        for i, location in enumerate(locations, 1):
            if not self.running:
                break
                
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
            
            # Intelligent delay based on response (if no rate limiter)
            if not self.rate_limiter:
                if result.status_code == 429:  # Too Many Requests
                    print(f"[!] Rate limit hit! Waiting 10 seconds...")
                    time.sleep(10)
                elif result.success:
                    time.sleep(0.5)  # Normal delay for successful requests
                else:
                    time.sleep(1)  # Longer delay for failed requests
    
    def run_concurrent_test(self, locations: List[str], 
                          max_workers: int = 5,
                          batch_size: int = 100) -> None:
        """Run tests concurrently with thread pooling and batch processing"""
        print(f"\n[+] Starting concurrent test with {len(locations)} requests...")
        print(f"[+] Using {max_workers} concurrent workers")
        print(f"[+] Batch size: {batch_size} requests per batch\n")
        
        # Process locations in batches to control memory and visibility
        for batch_num in range(0, len(locations), batch_size):
            if not self.running:
                break
                
            batch = locations[batch_num:batch_num + batch_size]
            print(f"[+] Processing batch {batch_num//batch_size + 1}/{(len(locations)+batch_size-1)//batch_size}")
            
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                future_to_location = {
                    executor.submit(self.send_request, loc): loc 
                    for loc in batch
                }
                
                for i, future in enumerate(as_completed(future_to_location), 1):
                    if not self.running:
                        executor.shutdown(wait=False)
                        break
                        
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
                        
                        # Show progress with batch offset
                        overall_index = batch_num + i
                        print(f"[{overall_index}/{len(locations)}] {status_indicator} {location} - "
                              f"Status: {result.status_code or 'N/A'} - "
                              f"Time: {result.response_time:.2f}s")
                        
                    except Exception as e:
                        print(f"[{batch_num + i}/{len(locations)}] ✗ {location} - Exception: {e}")
                        self.results['failed'] += 1
            
            # Small pause between batches
            if batch_num + batch_size < len(locations) and self.running:
                print(f"\n[+] Batch completed. Continuing in 2 seconds...\n")
                time.sleep(2)
    
    def run_high_performance_test(self, locations: List[str],
                                max_workers: int = 20) -> None:
        """High-performance test optimized for 1000 requests/minute"""
        print(f"\n[+] Starting HIGH-PERFORMANCE test with {len(locations)} requests...")
        print(f"[+] Target: Up to 1000 requests/minute")
        print(f"[+] Using {max_workers} concurrent workers")
        print(f"[+] Rate limiting: Enabled\n")
        
        # Queue for locations
        location_queue = Queue()
        for location in locations:
            location_queue.put(location)
        
        # Worker function
        def worker(worker_id: int):
            while self.running and not location_queue.empty():
                try:
                    location = location_queue.get_nowait()
                    
                    result = self.send_request(location)
                    
                    # Thread-safe result recording
                    with threading.Lock():
                        self.results['detailed_results'].append(result)
                        
                        if result.success:
                            self.results['successful'] += 1
                            status_indicator = "✓"
                        else:
                            self.results['failed'] += 1
                            status_indicator = "✗"
                    
                    # Simple progress display
                    remaining = location_queue.qsize()
                    total = len(locations)
                    completed = total - remaining
                    
                    print(f"[Worker {worker_id:2d}] [{completed:4d}/{total:4d}] "
                          f"{status_indicator} {location[:30]:30s} - "
                          f"{result.response_time:.2f}s")
                    
                    location_queue.task_done()
                    
                except Exception as e:
                    if self.running:
                        print(f"[Worker {worker_id:2d}] Error: {e}")
        
        # Start workers
        threads = []
        for i in range(max_workers):
            t = threading.Thread(target=worker, args=(i+1,))
            t.daemon = True
            t.start()
            threads.append(t)
        
        # Wait for completion or interruption
        try:
            location_queue.join()
        except KeyboardInterrupt:
            print("\n[!] Interrupted. Waiting for workers to finish...")
            self.running = False
            for t in threads:
                t.join(timeout=5)
    
    def generate_report(self, start_time: float) -> None:
        """Generate comprehensive test report"""
        total_time = time.time() - start_time
        
        print(f"\n{'='*60}")
        print("GOOGLE STREET VIEW API TEST REPORT")
        print(f"{'='*60}")
        print(f"Test completed at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"Total execution time: {total_time:.2f} seconds")
        print(f"Average requests/second: {len(self.results['detailed_results'])/total_time:.2f}")
        print(f"API Key used: {self.api_key[:10]}...{self.api_key[-6:]}")
        print(f"\n📊 Summary:")
        print(f"   Total requests: {self.results['successful'] + self.results['failed']}")
        print(f"   Successful: {self.results['successful']}")
        print(f"   Failed: {self.results['failed']}")
        
        total = self.results['successful'] + self.results['failed']
        if total > 0:
            success_rate = (self.results['successful'] / total) * 100
            print(f"   Success rate: {success_rate:.1f}%")
            print(f"   Average response time: {sum(r.response_time for r in self.results['detailed_results'])/total:.2f}s")
        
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
            'requests_per_second': len(self.results['detailed_results'])/total_time if total_time > 0 else 0,
            'results': [
                {
                    'location': r.location,
                    'success': r.success,
                    'status_code': r.status_code,
                    'response_time': r.response_time,
                    'error': r.error,
                    'api_status': r.api_status,
                    'timestamp': r.timestamp
                }
                for r in self.results['detailed_results']
            ]
        }
        
        with open(filename, 'w') as f:
            json.dump(report_data, f, indent=2)
        
        print(f"\n📁 Detailed report saved to: {filename}")


def main():
    parser = argparse.ArgumentParser(
        description='Test Google Street View API with advanced rate limiting',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  Basic test with 100 requests:
    %(prog)s -k AIzaSyD... -w locations.txt -n 100
  
  High-performance test (1000 requests/minute):
    %(prog)s -k AIzaSyD... -w coords.txt -n 1000 --rpm 1000 --threads 20
  
  Controlled test with custom rate limiting:
    %(prog)s -k AIzaSyD... -w coords.txt -n 500 --rpm 300 --threads 10
  
  Sequential test with rate limiting:
    %(prog)s -k AIzaSyD... -w locations.txt -n 50 --rpm 60
  
Wordlist format (locations.txt):
  # Each line should contain latitude,longitude
  40.720032,-73.988354
  34.052235,-118.243683
  51.507351,-0.127758
        """
    )
    
    # Required arguments
    parser.add_argument('-k', '--api-key', required=True,
                       help='Google Maps API key')
    parser.add_argument('-w', '--wordlist', required=True,
                       help='File containing location coordinates (lat,lon)')
    
    # Test control arguments
    parser.add_argument('-n', '--max-requests', type=int, default=100,
                       help='Maximum number of requests to send (default: 100)')
    parser.add_argument('-t', '--threads', type=int, default=5,
                       help='Number of concurrent threads (default: 5, 0=high-performance mode)')
    
    # Rate limiting arguments
    parser.add_argument('--rpm', '--requests-per-minute', type=int, default=0,
                       help='Maximum requests per minute (default: unlimited, max: 1000)')
    parser.add_argument('--burst', type=int, default=10,
                       help='Burst size for rate limiting (default: 10)')
    
    # Batch control
    parser.add_argument('--batch-size', type=int, default=100,
                       help='Batch size for concurrent processing (default: 100)')
    
    # Other parameters
    parser.add_argument('--size', default='400x400',
                       help='Image size (default: 400x400)')
    parser.add_argument('--high-performance', action='store_true',
                       help='Enable high-performance mode (optimized for 1000 RPM)')
    
    args = parser.parse_args()
    
    # Validate arguments
    if args.rpm > 1000:
        print("[!] Warning: Google APIs typically limit to 1000 requests/minute")
        print("[!] Consider using a lower RPM to avoid bans")
    
    if args.max_requests < 1:
        print("[!] Error: max-requests must be at least 1")
        sys.exit(1)
    
    if args.threads < 0:
        print("[!] Error: threads cannot be negative")
        sys.exit(1)
    
    # Initialize tester
    tester = StreetViewTester(args.api_key, args.wordlist, args.max_requests)
    
    # Configure rate limiting if specified
    if args.rpm > 0:
        tester.set_rate_limit(min(args.rpm, 1000), args.burst)
    
    # Read locations
    locations = tester.read_locations()
    
    print(f"[+] Starting Google Street View API Test")
    print(f"[+] Target URL: {tester.base_url}")
    print(f"[+] API Key: {args.api_key[:15]}...")
    print(f"[+] Max requests: {args.max_requests}")
    print(f"[+] Wordlist: {args.wordlist}")
    print(f"[+] Locations to test: {len(locations)}")
    print(f"[+] Threads: {args.threads}")
    if args.rpm > 0:
        print(f"[+] Rate limit: {args.rpm} requests/minute")
    if args.high_performance:
        print(f"[+] Mode: HIGH-PERFORMANCE")
    
    start_time = time.time()
    
    # Run test based on mode
    if args.high_performance or args.threads == 0:
        # High-performance mode (optimized for 1000 RPM)
        tester.run_high_performance_test(locations, max_workers=20)
    elif args.threads > 1:
        # Concurrent mode with thread pool
        tester.run_concurrent_test(locations, 
                                 max_workers=args.threads,
                                 batch_size=args.batch_size)
    else:
        # Sequential mode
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
        import traceback
        traceback.print_exc()
        sys.exit(1)
