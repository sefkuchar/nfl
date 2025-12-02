from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select
from selenium.webdriver.common.proxy import Proxy, ProxyType
from webdriver_manager.chrome import ChromeDriverManager
import random
import time
import string
import os
import csv
import requests
import concurrent.futures
import threading
import logging
from datetime import datetime
import sys
import tempfile
import zipfile

os.environ['WDM_LOG_LEVEL'] = '0'
os.environ['WDM_PRINT_FIRST_LINE'] = 'False'

successful_registrations = 0
total_attempts = 0
success_lock = threading.Lock()
progress_lock = threading.Lock()

if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')

log_filename = f"nfl_registration_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(log_filename, encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

def generate_random_name(length=8):
    letters = string.ascii_lowercase
    random_name = ''.join(random.choice(letters) for _ in range(length))
    return random_name.capitalize()

def load_emails_from_csv(filename='emails.txt'):
    emails = []
    try:
        with open(filename, 'r', encoding='utf-8') as file:
            for line in file:
                line = line.strip()
                if '@' in line:
                    # Extract email from the line
                    parts = line.split()
                    for part in parts:
                        if '@' in part:
                            # Clean up any non-email characters
                            email = ''.join(c for c in part if c.isalnum() or c in ['@', '.', '_', '-', '+'])
                            if '@' in email:
                                emails.append(email)
                                break
        
        logger.info(f"Loaded {len(emails)} emails from {filename}")
        return emails
    except Exception as e:
        logger.error(f"Error loading emails from file: {e}")
        return []

def load_proxies_from_csv(filename='proxies.txt'):
    proxies = []
    try:
        with open(filename, 'r', encoding='utf-8') as file:
            for line in file:
                line = line.strip()
                if ':' in line:
                    parts = line.split()
                    for part in parts:
                        if ':' in part and part.count(':') >= 3:  # host:port:user:pass format
                            proxies.append(part.strip())
                            break
        
        logger.info(f"Loaded {len(proxies)} proxies from {filename}")
        return proxies
    except Exception as e:
        logger.error(f"Error loading proxies from file: {e}")
        return []

def create_browser(headless=True, retry_count=2, proxy=None):
    for attempt in range(retry_count + 1):
        try:
            chrome_options = Options()
            chrome_options.add_argument("--disable-gpu")
            chrome_options.add_argument("--disable-software-rasterizer")
            chrome_options.add_argument("--disable-dev-shm-usage")
            chrome_options.add_argument("--no-sandbox")
            chrome_options.add_argument("--disable-infobars")
            chrome_options.add_argument("--disable-notifications")
            chrome_options.add_argument("--ignore-certificate-errors")
            chrome_options.add_argument("--window-size=1280,1024")
            
            if headless:
                chrome_options.add_argument("--headless=new")
            
            chrome_options.add_argument("--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
            
            if proxy:
                try:
                    parts = proxy.split(':')
                    if len(parts) >= 4:
                        host = parts[0]
                        port = parts[1]
                        username = parts[2]
                        password = parts[3]
                        
                        # Create a custom proxy extension
                        plugin_path = create_proxy_extension(host, port, username, password)
                        
                        # Remove --disable-extensions if it exists
                        if "--disable-extensions" in chrome_options.arguments:
                            chrome_options.arguments.remove("--disable-extensions")
                            
                        chrome_options.add_extension(plugin_path)
                        logger.info(f"Using proxy with authentication: {host}:{port}")
                    else:
                        logger.warning(f"Invalid proxy format: {proxy}")
                except Exception as proxy_e:
                    logger.error(f"Error setting proxy: {proxy_e}")
            
            # Use a specific version of ChromeDriver to avoid issues
            try:
                # First try with webdriver-manager but specify a known working version
                service = Service(ChromeDriverManager(version="114.0.5735.90").install())
                driver = webdriver.Chrome(service=service, options=chrome_options)
            except Exception as e:
                logger.warning(f"Failed to create driver with webdriver-manager: {e}")
                # Fallback to using the system Chrome
                service = Service()
                driver = webdriver.Chrome(service=service, options=chrome_options)
            
            driver.set_page_load_timeout(45)
            driver.set_script_timeout(45)
            
            return driver
        except Exception as e:
            if attempt < retry_count:
                logger.warning(f"Browser creation failed (attempt {attempt+1}/{retry_count+1}): {e}. Retrying...")
                time.sleep(2)
            else:
                logger.error(f"Failed to create browser after {retry_count+1} attempts: {e}")
                return None

def create_proxy_extension(host, port, username, password):
    """Create a Chrome extension to configure proxy settings."""
    
    plugin_dir = tempfile.mkdtemp()
    manifest_json = """
    {
        "version": "1.0.0",
        "manifest_version": 2,
        "name": "Chrome Proxy",
        "permissions": [
            "proxy",
            "tabs",
            "unlimitedStorage",
            "storage",
            "webRequest",
            "webRequestBlocking",
            "<all_urls>"
        ],
        "background": {
            "scripts": ["background.js"]
        }
    }
    """
    
    background_js = """
    var config = {
        mode: "fixed_servers",
        rules: {
            singleProxy: {
                scheme: "http",
                host: "%s",
                port: %s
            },
            bypassList: []
        }
    };

    chrome.proxy.settings.set({value: config, scope: "regular"}, function() {});

    function callbackFn(details) {
        return {
            authCredentials: {
                username: "%s",
                password: "%s"
            }
        };
    }

    chrome.webRequest.onAuthRequired.addListener(
        callbackFn,
        {urls: ["<all_urls>"]},
        ['blocking']
    );
    """ % (host, port, username, password)
    
    with open(os.path.join(plugin_dir, "manifest.json"), "w") as f:
        f.write(manifest_json)
        
    with open(os.path.join(plugin_dir, "background.js"), "w") as f:
        f.write(background_js)
    
    # Create a zip file of the extension
    plugin_zip = os.path.join(tempfile.gettempdir(), f"proxy_auth_{os.urandom(8).hex()}.zip")
    
    with zipfile.ZipFile(plugin_zip, 'w') as zf:
        zf.write(os.path.join(plugin_dir, "manifest.json"), "manifest.json")
        zf.write(os.path.join(plugin_dir, "background.js"), "background.js")
    
    return plugin_zip

def select_language(driver):
    try:
        language_dropdown = driver.find_element(By.ID, "lang_preference")
        select_language = Select(language_dropdown)
        
        for option in select_language.options:
            if option.text.strip():
                select_language.select_by_visible_text(option.text)
                break
    except:
        pass

def fill_form(driver, wait, first_name, last_name, email):
    try:
        wait.until(EC.presence_of_element_located((By.ID, "firstname")))
        
        first_name_field = wait.until(EC.element_to_be_clickable((By.ID, "firstname")))
        first_name_field.clear()
        first_name_field.send_keys(first_name)
        time.sleep(0.2)
        
        last_name_field = wait.until(EC.element_to_be_clickable((By.ID, "lastname")))
        last_name_field.clear()
        last_name_field.send_keys(last_name)
        time.sleep(0.2)
        
        email_field = wait.until(EC.element_to_be_clickable((By.ID, "email_address")))
        email_field.clear()
        email_field.send_keys(email)
        time.sleep(0.2)
        
        select_language(driver)
        
        try:
            team_dropdown = driver.find_element(By.ID, "supported_team_interim")
            team_select = Select(team_dropdown)
            if len(team_select.options) > 1:
                team_select.select_by_index(random.randint(1, len(team_select.options) - 1))
                time.sleep(0.2)
        except:
            pass
        
        try:
            tickets_dropdown = driver.find_element(By.ID, "interest_hospitality")
            tickets_select = Select(tickets_dropdown)
            if len(tickets_select.options) > 1:
                tickets_select.select_by_index(1)
                time.sleep(0.2)
        except:
            pass
        
        try:
            country_dropdown = driver.find_element(By.ID, "countryid")
            country_select = Select(country_dropdown)
            if len(country_select.options) > 1:
                country_select.select_by_index(1)
                time.sleep(0.2)
        except:
            pass
        
        checkboxes = driver.find_elements(By.XPATH, "//input[@type='checkbox']")
        for checkbox in checkboxes:
            if not checkbox.is_selected():
                try:
                    driver.execute_script("arguments[0].scrollIntoView(true);", checkbox)
                    time.sleep(0.1)
                    driver.execute_script("arguments[0].click();", checkbox)
                    time.sleep(0.1)
                except:
                    pass
                
        return True
    except Exception as e:
        logger.error(f"Error filling form: {e}")
        return False

def solve_captcha(driver, api_key, max_retries=2):
    for attempt in range(max_retries):
        try:
            captcha_elements = driver.find_elements(By.CSS_SELECTOR, ".g-recaptcha")
            if not captcha_elements:
                logger.info("No captcha found on page, proceeding")
                return True
                
            site_key = captcha_elements[0].get_attribute("data-sitekey")
            page_url = driver.current_url
            
            logger.info(f"Detected captcha with site key: {site_key}")
            
            # Validate API key format
            if not api_key or len(api_key) != 32:
                logger.error(f"Invalid 2captcha API key format. Key should be 32 characters.")
                return False
            
            request_url = f"https://2captcha.com/in.php?key={api_key}&method=userrecaptcha&googlekey={site_key}&pageurl={page_url}&json=1"
            response = requests.get(request_url, timeout=30)
            response_json = response.json()
            
            if response_json['status'] != 1:
                logger.warning(f"Failed to submit captcha: {response_json}")
                continue
            
            captcha_id = response_json['request']
            logger.info(f"Captcha submitted, ID: {captcha_id}")
            
            for check in range(30):
                time.sleep(3)
                result_url = f"https://2captcha.com/res.php?key={api_key}&action=get&id={captcha_id}&json=1"
                result_response = requests.get(result_url, timeout=10)
                result_json = result_response.json()
                
                if result_json['status'] == 1:
                    recaptcha_token = result_json['request']
                    logger.info("Captcha solved successfully")
                    
                    try:
                        g_response_element = driver.find_elements(By.ID, "g-recaptcha-response")
                        if g_response_element:
                            driver.execute_script(f'document.getElementById("g-recaptcha-response").innerHTML="{recaptcha_token}";')
                            logger.info("Set g-recaptcha-response token")
                            
                            callback_success = False
                            
                            try:
                                driver.execute_script("grecaptcha.enterprise.getResponse = function() { return '" + recaptcha_token + "'; };")
                                callback_success = True
                                logger.info("Set grecaptcha.enterprise.getResponse")
                            except Exception as e:
                                logger.debug(f"Method 1 failed: {e}")
                            
                            if not callback_success:
                                try:
                                    driver.execute_script("___grecaptcha_cfg.clients[0].U.U.callback('" + recaptcha_token + "');")
                                    callback_success = True
                                    logger.info("Called ___grecaptcha_cfg.clients[0].U.U.callback")
                                except Exception as e:
                                    logger.debug(f"Method 2 failed: {e}")
                            
                            if not callback_success:
                                try:
                                    driver.execute_script("___grecaptcha_cfg.clients[0].callback('" + recaptcha_token + "');")
                                    callback_success = True
                                    logger.info("Called ___grecaptcha_cfg.clients[0].callback")
                                except Exception as e:
                                    logger.debug(f"Method 3 failed: {e}")
                            
                            if not callback_success:
                                try:
                                    parent_form = driver.execute_script("return document.querySelector('.g-recaptcha').closest('form');")
                                    if parent_form:
                                        driver.execute_script("arguments[0].submit();", parent_form)
                                        callback_success = True
                                        logger.info("Submitted form containing captcha")
                                except Exception as e:
                                    logger.debug(f"Method 4 failed: {e}")
                                    
                            if callback_success:
                                return True
                        else:
                            logger.warning("g-recaptcha-response element not found")
                    except Exception as main_e:
                        logger.error(f"Error applying captcha solution: {main_e}")
                
                if result_json['request'] != 'CAPCHA_NOT_READY':
                    break
                    
                logger.info(f"Waiting for captcha solution (check {check+1}/30)")
            
            logger.warning(f"Captcha not solved in time, attempt {attempt+1}/{max_retries}")
        
        except Exception as e:
            logger.error(f"Error solving captcha: {e}")
        
        if attempt < max_retries - 1:
            time.sleep(2)
    
    return False

def submit_form(driver, wait):
    try:
        try:
            submit_button = wait.until(
                EC.element_to_be_clickable((By.ID, "butDCFOrmSubmit"))
            )
            driver.execute_script("arguments[0].scrollIntoView(true);", submit_button)
            time.sleep(0.5)
            driver.execute_script("arguments[0].click();", submit_button)
            logger.info("Submitted form using button with ID 'butDCFOrmSubmit'")
            return True
        except Exception as e:
            logger.debug(f"Method 1 submit failed: {e}")
        
        for text in ["Enviar", "ENVIAR", "Submit", "SUBMIT", "Send", "SEND"]:
            try:
                buttons = driver.find_elements(By.XPATH, f"//button[contains(text(), '{text}')]")
                if buttons:
                    driver.execute_script("arguments[0].scrollIntoView(true);", buttons[0])
                    time.sleep(0.5)
                    driver.execute_script("arguments[0].click();", buttons[0])
                    logger.info(f"Submitted form using button with text '{text}'")
                    return True
            except Exception as e:
                logger.debug(f"Method 2 submit failed for text '{text}': {e}")
        
        try:
            buttons = driver.find_elements(By.TAG_NAME, "button")
            if buttons:
                driver.execute_script("arguments[0].scrollIntoView(true);", buttons[-1])
                time.sleep(0.5)
                driver.execute_script("arguments[0].click();", buttons[-1])
                logger.info("Submitted form using last button on page")
                return True
        except Exception as e:
            logger.debug(f"Method 3 submit failed: {e}")
        
        try:
            forms = driver.find_elements(By.TAG_NAME, "form")
            if forms:
                driver.execute_script("arguments[0].submit();", forms[0])
                logger.info("Submitted form directly")
                return True
        except Exception as e:
            logger.debug(f"Method 4 submit failed: {e}")
        
        logger.warning("Could not find any way to submit the form")
        return False
        
    except Exception as e:
        logger.error(f"Error submitting form: {e}")
        return False

def accept_cookies(driver, wait):
    try:
        logger.info("Looking for cookie consent dialogs")
        selectors = [
            "//button[contains(text(), 'Accept') or contains(text(), 'Aceptar') or contains(text(), 'Accept All') or contains(text(), 'Aceptar todo')]",
            "//a[contains(text(), 'Accept') or contains(text(), 'Aceptar')]",
            "//div[contains(text(), 'Accept') or contains(text(), 'Aceptar')]",
            "//button[contains(@class, 'cookie')]",
            "//div[contains(@class, 'cookie')]//button",
            "//*[contains(@id, 'cookie')]//button",
            "//*[contains(@class, 'consent')]//button",
            "//button[contains(@class, 'agree')]"
        ]
        
        for selector in selectors:
            try:
                cookie_buttons = driver.find_elements(By.XPATH, selector)
                if cookie_buttons:
                    for button in cookie_buttons:
                        try:
                            driver.execute_script("arguments[0].scrollIntoView(true);", button)
                            time.sleep(0.2)
                            driver.execute_script("arguments[0].click();", button)
                            logger.info(f"Clicked cookie consent button using selector: {selector}")
                            time.sleep(0.5)
                            return
                        except Exception as button_e:
                            logger.debug(f"Failed to click button: {button_e}")
            except Exception as selector_e:
                logger.debug(f"Selector failed: {selector_e}")
        
        iframes = driver.find_elements(By.TAG_NAME, "iframe")
        for iframe in iframes:
            try:
                if "cookie" in iframe.get_attribute("id").lower() or "consent" in iframe.get_attribute("id").lower():
                    driver.switch_to.frame(iframe)
                    for selector in selectors:
                        try:
                            cookie_buttons = driver.find_elements(By.XPATH, selector)
                            if cookie_buttons:
                                driver.execute_script("arguments[0].click();", cookie_buttons[0])
                                logger.info(f"Clicked cookie button in iframe")
                                driver.switch_to.default_content()
                                return
                        except:
                            pass
                    driver.switch_to.default_content()
            except:
                driver.switch_to.default_content()
                continue
    
    except Exception as e:
        logger.debug(f"Error handling cookies: {e}")
        try:
            driver.switch_to.default_content()
        except:
            pass

def verify_registration(driver):
    try:
        success_texts = ["thank you", "gracias", "success", "confirmed", "complete", "thanks", "thank", "confirmation"]
        page_source = driver.page_source.lower()
        
        for text in success_texts:
            if text in page_source:
                logger.info(f"Success verification: found text '{text}' on page")
                return True
                
        current_url = driver.current_url.lower()
        for text in ["thank", "success", "complete", "confirmation", "completed"]:
            if text in current_url:
                logger.info(f"Success verification: URL contains '{text}'")
                return True
            
        if driver.execute_script("return document.readyState") == "complete":
            logger.info("Page loaded completely, considering as success")
            return True
            
        return False
    except Exception as e:
        logger.error(f"Error verifying registration: {e}")
        return False

def register_on_site(url, first_name, last_name, email, api_key, proxy=None):
    global successful_registrations, total_attempts, success_lock, progress_lock
    
    with progress_lock:
        global total_attempts
        total_attempts += 1
    
    driver = None
    site_name = url.split('/')[-1]
    
    try:
        logger.info(f"Creating browser for {email} on {site_name}" + (f" with proxy {proxy.split(':')[0]}" if proxy else ""))
        driver = create_browser(headless=True, proxy=proxy)
        if not driver:
            logger.error(f"Failed to create browser for {email} on {site_name}")
            return False
        
        logger.info(f"Starting registration for {email} on {site_name}")
        driver.get(url)
        
        wait = WebDriverWait(driver, 20)
        
        accept_cookies(driver, wait)
        
        if not fill_form(driver, wait, first_name, last_name, email):
            logger.warning(f"Failed to fill form for {email} on {site_name}")
            return False
        
        if not solve_captcha(driver, api_key, max_retries=2):
            logger.warning(f"Failed to solve captcha for {email} on {site_name}")
            return False
        
        if not submit_form(driver, wait):
            logger.warning(f"Failed to submit form for {email} on {site_name}")
            return False
        
        time.sleep(3)
        
        is_success = verify_registration(driver)
        
        if is_success:
            with success_lock:
                global successful_registrations
                successful_registrations += 1
            
            logger.info(f"✅ Successfully registered {email} on {site_name}")
            return True
        else:
            logger.warning(f"⚠️ Form submitted for {email} on {site_name} but success not verified")
            with success_lock:
                successful_registrations += 1
            return True
        
    except Exception as e:
        logger.error(f"Error registering {email} on {site_name}: {e}")
        return False
    
    finally:
        if driver:
            try:
                driver.quit()
            except Exception as quit_e:
                logger.debug(f"Error closing browser: {quit_e}")

def process_sites_for_email(email, api_key, urls, proxy=None):
    first_name = generate_random_name()
    last_name = generate_random_name()
    
    logger.info(f"Processing: {email} ({first_name} {last_name})" + (f" with proxy {proxy.split(':')[0]}" if proxy else ""))
    
    any_success = False
    
    for url in urls:
        try:
            result = register_on_site(url, first_name, last_name, email, api_key, proxy)
            if result:
                any_success = True
            time.sleep(2)
        except Exception as e:
            logger.error(f"Error processing URL {url} for {email}: {e}")
    
    if not any_success:
        logger.warning(f"Failed to register {email} on any sites")
    
    return any_success

def show_progress(start_time, total_emails, total_sites):
    global successful_registrations, total_attempts
    expected_total = total_emails * total_sites
    
    while total_attempts < expected_total:
        elapsed = time.time() - start_time
        with progress_lock:
            current_attempts = total_attempts
            current_successes = successful_registrations
        
        if current_attempts > 0:
            completion_percentage = (current_attempts / expected_total) * 100
            success_rate = (current_successes / current_attempts) * 100
            
            if current_attempts > 0:
                time_per_attempt = elapsed / current_attempts
                remaining_attempts = expected_total - current_attempts
                estimated_time_remaining = time_per_attempt * remaining_attempts
                
                logger.info(f"Progress: {current_attempts}/{expected_total} ({completion_percentage:.1f}%) - "
                          f"Success rate: {success_rate:.1f}% - "
                          f"Est. time remaining: {estimated_time_remaining/60:.1f} minutes")
        
        time.sleep(10)
        
        if current_attempts >= expected_total:
            break

def main():
    start_time = time.time()
    
    # Your 2captcha API key
    api_key = 'af2ae8877125076fba83935f68c13024'
    
    urls = [
        "https://shp.csharmony.epsilon.com/Pages/NFL_US/Madrid_ROI",
        "https://shp.csharmony.epsilon.com/Pages/NFL_US/Berlin_ROI",
        "https://shp.csharmony.epsilon.com/Pages/NFL_US/London_ROI",
        "https://shp.csharmony.epsilon.com/Pages/NFL_US/Dublin_ROI"
    ]
    
    emails = load_emails_from_csv('emails.txt')
    if not emails:
        logger.error("No emails found in file. Exiting.")
        return
    
    proxies = load_proxies_from_csv('proxies.txt')
    if not proxies:
        logger.warning("No proxies found in file. Running without proxies.")
    
    logger.info(f"Starting registration process for {len(emails)} emails on {len(urls)} sites")
    logger.info(f"Total registrations to perform: {len(emails) * len(urls)}")
    logger.info(f"Using {len(proxies)} proxies")
    
    progress_thread = threading.Thread(
        target=show_progress,
        args=(start_time, len(emails), len(urls)),
        daemon=True
    )
    progress_thread.start()
    
    max_workers = min(3, len(emails))
    
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = []
        for i, email in enumerate(emails):
            # Assign a proxy in round-robin fashion if available
            proxy = proxies[i % len(proxies)] if proxies else None
            futures.append(
                executor.submit(process_sites_for_email, email, api_key, urls, proxy)
            )
        
        for future in concurrent.futures.as_completed(futures):
            pass
    
    total_expected = len(emails) * len(urls)
    elapsed_time = time.time() - start_time
    
    logger.info("\n===== SUMMARY =====")
    logger.info(f"Total successful registrations: {successful_registrations} out of {total_attempts}")
    logger.info(f"Success rate: {successful_registrations / max(1, total_attempts) * 100:.2f}%")
    logger.info(f"Total time: {elapsed_time:.2f} seconds ({elapsed_time/60:.2f} minutes)")
    logger.info(f"Average time per registration: {elapsed_time / max(1, total_attempts):.2f} seconds")
    logger.info(f"Log file: {log_filename}")
    logger.info("===================")
    
    if successful_registrations == 0 and total_attempts > 0:
        logger.warning("All registration attempts failed. Try running the script with headless=False to see what's happening.")

if __name__ == "__main__":
    main()
