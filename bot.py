import asyncio
import logging
import json
import aiohttp
import os
import random
import shutil
import qrcode
from datetime import datetime, timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, Chat
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes, MessageHandler, filters
from telegram.constants import ParseMode, ChatMemberStatus
import pandas as pd
from io import BytesIO
from PIL import Image, ImageDraw, ImageFont
import time
import base64
import glob

# Configure logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)

class SubscriptionManager:
    """Manage user subscriptions"""
    def __init__(self):
        self.subscriptions_file = 'subscriptions.json'
        self.subscriptions = {}
        self.load_subscriptions()
    
    def load_subscriptions(self):
        """Load all subscriptions"""
        if os.path.exists(self.subscriptions_file):
            try:
                with open(self.subscriptions_file, 'r') as f:
                    self.subscriptions = json.load(f)
                logging.info(f"✅ Loaded {len(self.subscriptions)} subscriptions")
            except Exception as e:
                logging.error(f"❌ Error loading subscriptions: {e}")
    
    def save_subscriptions(self):
        """Save all subscriptions"""
        try:
            with open(self.subscriptions_file, 'w') as f:
                json.dump(self.subscriptions, f, indent=2)
        except Exception as e:
            logging.error(f"❌ Error saving subscriptions: {e}")
    
    def add_subscription(self, user_id, days=30):
        """Add or extend subscription"""
        user_id_str = str(user_id)
        now = datetime.now()
        
        if user_id_str in self.subscriptions:
            current_expiry = datetime.fromisoformat(self.subscriptions[user_id_str]['expiry'])
            if current_expiry > now:
                new_expiry = current_expiry + timedelta(days=days)
            else:
                new_expiry = now + timedelta(days=days)
        else:
            new_expiry = now + timedelta(days=days)
        
        self.subscriptions[user_id_str] = {
            'expiry': new_expiry.isoformat(),
            'activated_on': now.isoformat(),
            'status': 'active',
            'is_trial': False
        }
        self.save_subscriptions()
        logging.info(f"✅ Subscription added for user {user_id} until {new_expiry}")
        return new_expiry
    
    def add_trial(self, user_id, days=1):
        """Add free trial"""
        user_id_str = str(user_id)
        if user_id_str in self.subscriptions:
            return None
        
        now = datetime.now()
        new_expiry = now + timedelta(days=days)
        
        self.subscriptions[user_id_str] = {
            'expiry': new_expiry.isoformat(),
            'activated_on': now.isoformat(),
            'status': 'active',
            'is_trial': True
        }
        self.save_subscriptions()
        logging.info(f"🎁 Trial added for user {user_id} until {new_expiry}")
        return new_expiry
    
    def is_subscribed(self, user_id):
        """Check if user has active subscription"""
        user_id_str = str(user_id)
        if user_id_str not in self.subscriptions:
            return False
        
        expiry = datetime.fromisoformat(self.subscriptions[user_id_str]['expiry'])
        return datetime.now() < expiry
    
    def get_expiry(self, user_id):
        """Get subscription expiry date"""
        user_id_str = str(user_id)
        if user_id_str not in self.subscriptions:
            return None
        return datetime.fromisoformat(self.subscriptions[user_id_str]['expiry'])
    
    def days_remaining(self, user_id):
        """Get days remaining in subscription"""
        expiry = self.get_expiry(user_id)
        if not expiry:
            return 0
        delta = expiry - datetime.now()
        return max(0, delta.days)
    
    def is_trial(self, user_id):
        """Check if user is on trial"""
        user_id_str = str(user_id)
        if user_id_str not in self.subscriptions:
            return False
        return self.subscriptions[user_id_str].get('is_trial', False)
    
    def remove_subscription(self, user_id):
        """Remove user subscription"""
        user_id_str = str(user_id)
        if user_id_str in self.subscriptions:
            del self.subscriptions[user_id_str]
            self.save_subscriptions()


class UserConfig:
    """Individual user configuration and state"""
    def __init__(self, user_id):
        self.user_id = user_id
        self.channels = []
        self.api_url = "https://draw.ar-lottery01.com/WinGo/WinGo_1M/GetHistoryIssuePage.json"
        self.base_price = 10
        self.register_link = "https://your-registration-link.com"
        self.win_media_id = None
        self.lose_media_id = None
        self.use_table_format = True
        self.max_table_rows = 10
        self.banner_image = f"banner_{user_id}.jpg"
        
        # Prediction state - SEPARATE for each channel
        self.is_active = False
        self.last_processed_period = None
        self.current_multiplier = 1
        self.current_price = self.base_price
        self.predictions = {}  # Format: {channel_id: {period: {choice, amount, sent_time}}}
        self.prediction_table = []
        self.table_counter = 0
        self.consecutive_losses = 0
        self.consecutive_wins = 0
        self.prediction_history = []
        self.last_10_results = []
        self.pattern_memory = []
        
        # Performance optimization
        self.last_api_call = None
        self.cached_data = None
        self.data_cache_time = 1
        
        # Templates
        self.prediction_template = """
🎯<b>24/7 Aɪ Pʀᴇᴅɪᴄᴛɪᴏɴ</b>

<blockquote>📅<b>Pᴇʀɪᴏᴅ:-</b><code>{period}</code>
🎲<b>Iɴᴠᴇꜱᴛ:-</b> <b>{choice}</b>
🚀<b>Mᴜʟᴛɪᴩʟʏ:-</b><b>{multiplier}x</b>
💰<b>Pᴜʀᴄʜᴀꜱᴇ Pʀɪᴄᴇ:-</b> ₹{price}</blockquote>

<a href="{register_link}"><b>👉Rᴇɢɪꜱᴛᴇʀ Aɴᴅ Gᴇᴛ Bᴏɴᴜꜱ👈</b></a>
"""
        self.win_template = """
🎉 <b>WINNER! CONGRATULATIONS!</b> 🎉

✅ Prediction Successful

📅 Period: <code>{period}</code>
🎯 Result: <b>{result}</b>

💰 Great investment! Keep winning!
"""
        self.lose_template = """
😔 <b>Better Luck Next Time!</b>

📅 Period: <code>{period}</code>
🎯 Result: <b>{result}</b>

💪 Don't worry! Next prediction coming soon!
"""

    def to_dict(self):
        """Convert to dictionary for storage"""
        return {
            'user_id': self.user_id,
            'channels': self.channels,
            'api_url': self.api_url,
            'base_price': self.base_price,
            'register_link': self.register_link,
            'win_media_id': self.win_media_id,
            'lose_media_id': self.lose_media_id,
            'use_table_format': self.use_table_format,
            'max_table_rows': self.max_table_rows,
            'banner_image': self.banner_image,
            'is_active': self.is_active,
            'prediction_template': self.prediction_template,
            'win_template': self.win_template,
            'lose_template': self.lose_template
        }
    
    @classmethod
    def from_dict(cls, data):
        """Create from dictionary"""
        config = cls(data['user_id'])
        config.channels = data.get('channels', [])
        config.base_price = data.get('base_price', 10)
        config.register_link = data.get('register_link', 'https://your-registration-link.com')
        config.win_media_id = data.get('win_media_id')
        config.lose_media_id = data.get('lose_media_id')
        config.use_table_format = data.get('use_table_format', True)
        config.max_table_rows = data.get('max_table_rows', 10)
        config.banner_image = data.get('banner_image', f"banner_{data['user_id']}.jpg")
        config.is_active = data.get('is_active', False)
        config.prediction_template = data.get('prediction_template', config.prediction_template)
        config.win_template = data.get('win_template', config.win_template)
        config.lose_template = data.get('lose_template', config.lose_template)
        config.current_price = config.base_price
        return config
    
    def reset_state(self):
        """Reset prediction state to fresh start"""
        self.last_processed_period = None
        self.current_multiplier = 1
        self.current_price = self.base_price
        self.predictions = {}
        self.prediction_table = []
        self.table_counter = 0
        self.consecutive_losses = 0
        self.consecutive_wins = 0
        self.prediction_history = []
        self.last_10_results = []
        self.pattern_memory = []
        logging.info(f"🔄 Reset state for user {self.user_id}")
    
    def clear_user_data(self):
        """Clear all user data completely"""
        self.reset_state()
        self.channels = []
        self.base_price = 10
        self.register_link = "https://your-registration-link.com"
        self.win_media_id = None
        self.lose_media_id = None
        self.use_table_format = True
        self.max_table_rows = 10
        
        # Remove banner file if exists
        if os.path.exists(self.banner_image):
            try:
                os.remove(self.banner_image)
            except:
                pass
        
        logging.info(f"🗑️ Cleared all data for user {self.user_id}")


class WinGoBotMultiUser:
    def __init__(self, token):
        self.token = token
        self.users_file = 'users_config.json'
        self.admin_file = 'admin_config.json'
        self.settings_file = 'bot_settings.json'
        self.default_banner = 'banner.jpg'
        self.users = {}
        self.user_state = {}
        self.admin_ids = []
        self.subscription_manager = SubscriptionManager()
        self.reminder_task_started = False
        
        # Performance optimization - ZERO DELAY
        self.global_data_cache = None
        self.global_cache_time = None
        self.cache_duration = 0  # Zero cache delay
        
        # Rate limiting and error handling - ZERO DELAY
        self.rate_limit_delay = 0  # Zero delay between messages
        self.max_retries = 2
        self.retry_delay = 0  # Zero retry delay
        
        # Bot settings
        self.settings = {
            'mandatory_channel': '@YourChannel',
            'subscription_enabled': True,
            'subscription_price': 499,
            'subscription_days': 30,
            'trial_days': 1,
            'payment_upi': 'yourname@paytm',
            'payment_methods': ['upi', 'manual']
        }
        
        self.load_data()
        
    def load_data(self):
        """Load all configurations"""
        if os.path.exists(self.settings_file):
            try:
                with open(self.settings_file, 'r') as f:
                    self.settings.update(json.load(f))
            except Exception as e:
                logging.error(f"❌ Error loading settings: {e}")
        else:
            self.save_settings()
        
        if os.path.exists(self.admin_file):
            try:
                with open(self.admin_file, 'r') as f:
                    data = json.load(f)
                    self.admin_ids = data.get('admin_ids', [6484788124])
            except Exception as e:
                logging.error(f"❌ Error loading admin config: {e}")
                self.admin_ids = [6484788124]
        else:
            self.admin_ids = [6484788124]
            self.save_admin_config()
        
        if os.path.exists(self.users_file):
            try:
                with open(self.users_file, 'r') as f:
                    data = json.load(f)
                    for user_id_str, user_data in data.items():
                        user_id = int(user_id_str)
                        self.users[user_id] = UserConfig.from_dict(user_data)
                logging.info(f"✅ Loaded {len(self.users)} user configurations")
            except Exception as e:
                logging.error(f"❌ Error loading users: {e}")
    
    def save_settings(self):
        """Save bot settings"""
        try:
            with open(self.settings_file, 'w') as f:
                json.dump(self.settings, f, indent=2)
        except Exception as e:
            logging.error(f"❌ Error saving settings: {e}")
    
    def save_user_config(self, user_id):
        """Save specific user configuration"""
        try:
            all_data = {}
            if os.path.exists(self.users_file):
                with open(self.users_file, 'r') as f:
                    all_data = json.load(f)
            
            all_data[str(user_id)] = self.users[user_id].to_dict()
            
            with open(self.users_file, 'w') as f:
                json.dump(all_data, f, indent=2)
            logging.info(f"💾 Saved config for user {user_id}")
        except Exception as e:
            logging.error(f"❌ Error saving user config: {e}")
    
    def save_admin_config(self):
        """Save admin configuration"""
        try:
            with open(self.admin_file, 'w') as f:
                json.dump({'admin_ids': self.admin_ids}, f, indent=2)
        except Exception as e:
            logging.error(f"❌ Error saving admin config: {e}")
    
    def get_or_create_user(self, user_id):
        """Get existing user config or create new one"""
        if user_id not in self.users:
            self.users[user_id] = UserConfig(user_id)
            if os.path.exists(self.default_banner) and not os.path.exists(self.users[user_id].banner_image):
                shutil.copy(self.default_banner, self.users[user_id].banner_image)
            self.save_user_config(user_id)
        return self.users[user_id]
    
    async def check_channel_membership(self, context: ContextTypes.DEFAULT_TYPE, user_id: int, channel_id: str) -> bool:
        """Check if user is member of channel with retry logic"""
        max_retries = 2
        for attempt in range(max_retries):
            try:
                if channel_id.startswith('@'):
                    chat_id = channel_id
                elif channel_id.startswith('-100'):
                    chat_id = int(channel_id)
                else:
                    chat_id = channel_id
                
                member = await context.bot.get_chat_member(
                    chat_id=chat_id,
                    user_id=user_id
                )
                return member.status in [ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER]
            except Exception as e:
                if attempt < max_retries - 1:
                    logging.warning(f"⚠️ Membership check attempt {attempt + 1} failed for {channel_id}: {e}")
                    await asyncio.sleep(0)
                else:
                    logging.error(f"❌ Error checking membership for {channel_id}: {e}")
                    return False
        return False
    
    def generate_upi_qr(self, amount):
        """Generate UPI QR code"""
        upi_id = self.settings.get('payment_upi', 'yourname@paytm')
        upi_string = f"upi://pay?pa={upi_id}&am={amount}&cu=INR&tn=Subscription Payment"
        
        qr = qrcode.QRCode(version=1, box_size=10, border=5)
        qr.add_data(upi_string)
        qr.make(fit=True)
        
        img = qr.make_image(fill_color="black", back_color="white")
        
        os.makedirs("temp", exist_ok=True)
        qr_path = f"temp/upi_qr_{int(time.time())}.png"
        img.save(qr_path)
        return qr_path
    
    def get_big_small(self, num):
        """Determine if number is BIG or SMALL"""
        return 'SMALL' if num <= 4 else 'BIG'
    
    def get_color(self, num):
        """Determine color of number"""
        if num == 0:
            return 'GREEN'
        elif num in [1, 3, 5, 7, 9]:
            return 'RED'
        else:
            return 'VIOLET'
    
    async def fetch_live_data(self):
        """Fetch live data from the WinGo API with caching and retry logic"""
        if (self.global_data_cache and self.global_cache_time and 
            (datetime.now() - self.global_cache_time).total_seconds() < self.cache_duration):
            return self.global_data_cache
        
        url = "https://draw.ar-lottery01.com/WinGo/WinGo_1M/GetHistoryIssuePage.json"
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Accept': '*/*',
            'Accept-Language': 'en-US,en;q=0.9',
            'Origin': 'https://draw.ar-lottery01.com',
            'Referer': 'https://draw.ar-lottery01.com/',
            'Accept-Encoding': 'gzip, deflate, br'
        }
        
        max_retries = 2
        for attempt in range(max_retries):
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.get(url, headers=headers, timeout=5) as response:
                        if response.status != 200:
                            logging.error(f"❌ API returned status code: {response.status}")
                            if attempt < max_retries - 1:
                                await asyncio.sleep(0)
                                continue
                            return None
                        
                        content_type = response.headers.get('Content-Type', '').lower()
                        
                        if 'application/json' in content_type:
                            data = await response.json()
                        else:
                            text_content = await response.text()
                            try:
                                data = json.loads(text_content)
                            except json.JSONDecodeError:
                                logging.error(f"❌ Failed to parse response")
                                if attempt < max_retries - 1:
                                    await asyncio.sleep(0)
                                    continue
                                return None
                        
                        if data.get('data') and data['data'].get('list'):
                            data_list = data['data']['list']
                            formatted_data = []
                            for item in data_list:
                                try:
                                    number_str = str(item.get('number', '0'))
                                    number_clean = ''.join(filter(str.isdigit, number_str))
                                    number = int(number_clean[0]) if number_clean else 0
                                    
                                    formatted_item = {
                                        'issueNumber': item.get('issueNumber'),
                                        'number': number,
                                        'color': self.get_color(number),
                                        'big_small': self.get_big_small(number),
                                        'premium': item.get('premium', ''),
                                        'sum': item.get('sum', '')
                                    }
                                    formatted_data.append(formatted_item)
                                except Exception as e:
                                    continue
                            
                            self.global_data_cache = formatted_data
                            self.global_cache_time = datetime.now()
                            
                            return formatted_data if formatted_data else None
                        return None
                    
            except Exception as e:
                logging.error(f"❌ Error fetching data (attempt {attempt + 1}): {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(0)
                    continue
                return None
        
        return None
    
    def analyze_pattern_ai_advanced(self, user_config, data_list, channel_id=None):
        """AI-powered prediction algorithm with DIFFERENT predictions for each channel"""
        if not data_list or len(data_list) < 5:
            # Use channel_id to generate different seeds for randomness
            seed_value = hash(f"{user_config.user_id}_{channel_id}") % 1000
            random.seed(seed_value)
            return random.choice(['BIG', 'SMALL'])
        
        analysis_depth = min(10, len(data_list))
        recent_data = data_list[:analysis_depth]
        results = [item['big_small'] for item in recent_data]
        numbers = [item['number'] for item in recent_data]
        
        # Use channel_id to create different analysis patterns
        channel_seed = hash(f"{user_config.user_id}_{channel_id}") % 1000
        random.seed(channel_seed)
        
        # Factor 1: Current streak analysis
        current_streak_type = results[0]
        current_streak_length = 1
        for i in range(1, len(results)):
            if results[i] == current_streak_type:
                current_streak_length += 1
            else:
                break
        
        # Factor 2: Frequency distribution
        big_count = results.count('BIG')
        small_count = results.count('SMALL')
        
        # Factor 3: Gap analysis
        def get_gap_since(results, target):
            for i, result in enumerate(results):
                if result == target:
                    return i
            return len(results)
        
        gap_big = get_gap_since(results, 'BIG')
        gap_small = get_gap_since(results, 'SMALL')
        
        # Scoring system with channel-specific variations
        big_score = 0
        small_score = 0
        
        # Rule 1: Streak reversal
        if current_streak_length >= 2:
            if current_streak_type == 'BIG':
                small_score += 3 + (channel_seed % 2)  # Add variation
            else:
                big_score += 3 + (channel_seed % 2)
        
        # Rule 2: Frequency balance
        if big_count > small_count + 2:
            small_score += 2
        elif small_count > big_count + 2:
            big_score += 2
        
        # Rule 3: Gap-based prediction
        if gap_big > gap_small + 2:
            big_score += 2
        elif gap_small > gap_big + 2:
            small_score += 2
        
        # Add channel-specific random factor
        random_factor = (channel_seed % 3) - 1  # -1, 0, or 1
        if random_factor > 0:
            big_score += random_factor
        elif random_factor < 0:
            small_score += abs(random_factor)
        
        # Decision making
        if big_score > small_score:
            final_choice = 'BIG'
        elif small_score > big_score:
            final_choice = 'SMALL'
        else:
            # Simple tie-breaker with channel variation
            final_choice = 'SMALL' if (channel_seed % 2 == 0) else 'BIG'
        
        logging.info(f"[User {user_config.user_id}] 🎯 Channel {channel_id} prediction: {final_choice}")
        return final_choice
    
    def get_next_period(self, current_period):
        """Get next period number"""
        try:
            return str(int(current_period) + 1)
        except:
            import re
            numbers = re.findall(r'\d+', current_period)
            return str(int(numbers[-1]) + 1) if numbers else "000001"
    
    def format_message(self, template, data):
        """Format message with data"""
        message = template
        for key, value in data.items():
            message = message.replace(f'{{{key}}}', str(value))
        return message
    
    def cleanup_temp_files(self):
        """Clean up temporary files, keep only latest 10 images"""
        try:
            temp_files = glob.glob("temp/*.png")
            if len(temp_files) > 10:
                temp_files.sort(key=os.path.getctime)
                for old_file in temp_files[:-10]:
                    try:
                        os.remove(old_file)
                    except:
                        pass
        except Exception as e:
            logging.error(f"❌ Error cleaning temp files: {e}")
    
    def generate_prediction_table_image(self, user_config):
        """Generate FAST prediction table image with banner"""
        if not user_config.prediction_table:
            return None
            
        try:
            width = 940
            banner_height = 480
            header_height = 48
            row_height = 55
            table_rows = len(user_config.prediction_table)
            table_height = header_height + (table_rows * row_height)
            total_height = banner_height + table_height
            
            image = Image.new('RGB', (width, total_height), color='#ffffff')
            draw = ImageDraw.Draw(image)
            
            # Load fonts - optimized for speed
            try:
                header_font = ImageFont.truetype("arialbd.ttf", 20)
                cell_font = ImageFont.truetype("arialbd.ttf", 18)
                result_font = ImageFont.truetype("arialbd.ttf", 16)
            except:
                try:
                    header_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf", 20)
                    cell_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18)
                    result_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 16)
                except:
                    header_font = ImageFont.load_default()
                    cell_font = ImageFont.load_default()
                    result_font = ImageFont.load_default()
            
            # Load and draw banner - optimized
            banner_path = user_config.banner_image if os.path.exists(user_config.banner_image) else self.default_banner
            
            if os.path.exists(banner_path):
                try:
                    banner = Image.open(banner_path)
                    banner = banner.resize((width, banner_height), Image.Resampling.LANCZOS)
                    image.paste(banner, (0, 0))
                except Exception as e:
                    # Simple gradient fallback
                    for i in range(banner_height):
                        ratio = i / banner_height
                        r = int(5 + (20 * ratio))
                        g = int(20 + (50 * ratio))
                        b = int(40 + (80 * ratio))
                        draw.line([(0, i), (width, i)], fill=(r, g, b))
            else:
                # Simple gradient
                for i in range(banner_height):
                    ratio = i / banner_height
                    r = int(5 + (20 * ratio))
                    g = int(20 + (50 * ratio))
                    b = int(40 + (80 * ratio))
                    draw.line([(0, i), (width, i)], fill=(r, g, b))
            
            table_y = banner_height
            
            # Draw header
            draw.rectangle([(0, table_y), (width, table_y + header_height)], fill='#001f5c')
            
            headers = ["PERIOD", "INVESTMENT", "AMOUNT", "RESULT"]
            header_x_positions = [160, 440, 645, 850]
            
            for header, x_pos in zip(headers, header_x_positions):
                text_bbox = draw.textbbox((0, 0), header, font=header_font)
                text_width = text_bbox[2] - text_bbox[0]
                text_x = x_pos - (text_width // 2)
                draw.text((text_x, table_y + (header_height // 2) - 10), header, 
                         fill='white', font=header_font)
            
            # Draw rows - optimized
            for row_idx, row in enumerate(user_config.prediction_table):
                y = table_y + header_height + (row_idx * row_height)
                
                bg_color = '#f8f9fa' if row_idx % 2 == 0 else '#ffffff'
                draw.rectangle([(0, y), (width, y + row_height)], fill=bg_color)
                draw.line([(0, y), (width, y)], fill='#262626', width=1)
                
                separator_positions = [323, 565, 726]
                for sep_x in separator_positions:
                    draw.line([(sep_x, y), (sep_x, y + row_height)], fill='#262626', width=1)
                
                cell_y = y + (row_height // 2) - 9
                
                # Period
                text = str(row['period'])
                text_bbox = draw.textbbox((0, 0), text, font=cell_font)
                text_width = text_bbox[2] - text_bbox[0]
                draw.text((160 - (text_width // 2), cell_y), text, fill='#000000', font=cell_font)
                
                # Investment
                text = str(row['investment'])
                text_bbox = draw.textbbox((0, 0), text, font=cell_font)
                text_width = text_bbox[2] - text_bbox[0]
                draw.text((440 - (text_width // 2), cell_y), text, fill='#000000', font=cell_font)
                
                # Amount
                text = f"₹{row['amount']}"
                text_bbox = draw.textbbox((0, 0), text, font=cell_font)
                text_width = text_bbox[2] - text_bbox[0]
                draw.text((645 - (text_width // 2), cell_y), text, fill='#000000', font=cell_font)
                
                # Result
                result = row['result']
                if result == 'WIN':
                    pill_width = 80
                    pill_height = 32
                    pill_x = 850 - (pill_width // 2)
                    pill_y = y + (row_height // 2) - (pill_height // 2)
                    draw.rounded_rectangle(
                        [(pill_x, pill_y), (pill_x + pill_width, pill_y + pill_height)],
                        radius=16, fill='#28a745'
                    )
                    text_bbox = draw.textbbox((0, 0), result, font=result_font)
                    text_width = text_bbox[2] - text_bbox[0]
                    draw.text((850 - (text_width // 2), pill_y + 8), result, fill='white', font=result_font)
                    
                elif result == 'LOSE':
                    pill_width = 80
                    pill_height = 32
                    pill_x = 850 - (pill_width // 2)
                    pill_y = y + (row_height // 2) - (pill_height // 2)
                    draw.rounded_rectangle(
                        [(pill_x, pill_y), (pill_x + pill_width, pill_y + pill_height)],
                        radius=16, fill='#dc3545'
                    )
                    text_bbox = draw.textbbox((0, 0), result, font=result_font)
                    text_width = text_bbox[2] - text_bbox[0]
                    draw.text((850 - (text_width // 2), pill_y + 8), result, fill='white', font=result_font)
                    
                elif result == 'PENDING':
                    pill_width = 100
                    pill_height = 32
                    pill_x = 850 - (pill_width // 2)
                    pill_y = y + (row_height // 2) - (pill_height // 2)
                    draw.rounded_rectangle(
                        [(pill_x, pill_y), (pill_x + pill_width, pill_y + pill_height)],
                        radius=16, fill='#ffc107'
                    )
                    text_bbox = draw.textbbox((0, 0), result, font=result_font)
                    text_width = text_bbox[2] - text_bbox[0]
                    draw.text((850 - (text_width // 2), pill_y + 8), result, fill='#000000', font=result_font)
            
            os.makedirs("temp", exist_ok=True)
            image_path = f"temp/table_{user_config.user_id}_{int(time.time())}.png"
            image.save(image_path, quality=10, optimize=True)
            
            self.cleanup_temp_files()
            
            logging.info(f"📊 Table image generated: {image_path}")
            return image_path
            
        except Exception as e:
            logging.error(f"❌ Error generating table image: {e}")
            return None
    
    def add_prediction_to_table(self, user_config, period, choice, amount):
        """Add prediction to history table"""
        completed_predictions = sum(1 for p in user_config.prediction_table if p['result'] != 'PENDING')
        
        if completed_predictions >= user_config.max_table_rows:
            user_config.prediction_table = []
            logging.info(f"[User {user_config.user_id}] 🆕 Table reset after {completed_predictions} completed predictions")
        
        user_config.prediction_table.append({
            'period': period,
            'investment': choice,
            'amount': amount,
            'result': 'PENDING'
        })
        
        if len(user_config.prediction_table) > user_config.max_table_rows:
            user_config.prediction_table = user_config.prediction_table[-user_config.max_table_rows:]
    
    def update_prediction_result(self, user_config, period, is_win):
        """Update prediction result in table"""
        prediction_updated = False
        for prediction in user_config.prediction_table:
            if prediction['period'] == period and prediction['result'] == 'PENDING':
                prediction['result'] = 'WIN' if is_win else 'LOSE'
                user_config.table_counter += 1
                prediction_updated = True
                
                if is_win:
                    user_config.consecutive_wins += 1
                    user_config.consecutive_losses = 0
                else:
                    user_config.consecutive_losses += 1
                    user_config.consecutive_wins = 0
                break
        
        if prediction_updated:
            logging.info(f"[User {user_config.user_id}] Updated period {period}: {'WIN' if is_win else 'LOSE'}")
    
    async def send_message_with_retry(self, context, chat_id, text=None, photo_path=None, animation=None, parse_mode=None, max_retries=2):
        """Send message with retry logic and rate limiting"""
        for attempt in range(max_retries):
            try:
                await asyncio.sleep(self.rate_limit_delay)
                
                if photo_path and os.path.exists(photo_path):
                    with open(photo_path, 'rb') as photo:
                        await context.bot.send_photo(
                            chat_id=chat_id,
                            photo=photo,
                            caption=text,
                            parse_mode=parse_mode
                        )
                elif animation:
                    await context.bot.send_animation(
                        chat_id=chat_id,
                        animation=animation,
                        caption=text,
                        parse_mode=parse_mode
                    )
                else:
                    await context.bot.send_message(
                        chat_id=chat_id,
                        text=text,
                        parse_mode=parse_mode,
                        disable_web_page_preview=True
                    )
                return True
                
            except Exception as e:
                if attempt < max_retries - 1:
                    wait_time = self.retry_delay * (attempt + 1)
                    logging.warning(f"⚠️ Send attempt {attempt + 1} failed for {chat_id}, retrying in {wait_time}s: {e}")
                    await asyncio.sleep(wait_time)
                else:
                    logging.error(f"❌ Failed to send to {chat_id} after {max_retries} attempts: {e}")
                    return False
        return False
    
    async def send_prediction(self, context: ContextTypes.DEFAULT_TYPE, user_config, period, choice, channel):
        """Send DIFFERENT prediction to each channel"""
        logging.info(f"[User {user_config.user_id}] 📤 Sending DIFFERENT prediction for period {period} to {channel}: {choice}")
        
        # Generate prediction content
        if user_config.use_table_format and user_config.prediction_table:
            image_path = self.generate_prediction_table_image(user_config)
            
            caption = self.format_message(user_config.prediction_template, {
                'period': period,
                'choice': choice,
                'multiplier': user_config.current_multiplier,
                'price': user_config.current_price,
                'register_link': user_config.register_link
            })
        else:
            image_path = None
            caption = self.format_message(user_config.prediction_template, {
                'period': period,
                'choice': choice,
                'multiplier': user_config.current_multiplier,
                'price': user_config.current_price,
                'register_link': user_config.register_link
            })
        
        # Send to specific channel
        if image_path and os.path.exists(image_path):
            success = await self.send_message_with_retry(
                context, channel, text=caption, 
                photo_path=image_path, parse_mode=ParseMode.HTML
            )
        else:
            success = await self.send_message_with_retry(
                context, channel, text=caption, 
                parse_mode=ParseMode.HTML
            )
        
        if success:
            # Store prediction for this specific channel
            if channel not in user_config.predictions:
                user_config.predictions[channel] = {}
            
            user_config.predictions[channel][period] = {
                'choice': choice,
                'amount': user_config.current_price,
                'sent_time': datetime.now()
            }
            logging.info(f"[User {user_config.user_id}] ✅ Prediction sent to {channel}")
            return True
        else:
            logging.error(f"[User {user_config.user_id}] ❌ Failed to send to {channel}")
            return False
    
    async def send_result(self, context: ContextTypes.DEFAULT_TYPE, user_config, is_win, period, result, channel):
        """Send result to specific channel"""
        template = user_config.win_template if is_win else user_config.lose_template
        text = self.format_message(template, {'period': period, 'result': result})
        media_id = user_config.win_media_id if is_win else user_config.lose_media_id
        
        completed_predictions = sum(1 for p in user_config.prediction_table if p['result'] != 'PENDING')
        
        # Generate table image if needed
        image_path = None
        if completed_predictions >= user_config.max_table_rows:
            image_path = self.generate_prediction_table_image(user_config)
        
        # Send media if available
        if media_id:
            await self.send_message_with_retry(context, channel, animation=media_id)
        
        # Send result message
        if image_path and os.path.exists(image_path):
            await self.send_message_with_retry(
                context, channel, text=text, 
                photo_path=image_path, parse_mode=ParseMode.HTML
            )
        else:
            await self.send_message_with_retry(
                context, channel, text=text, 
                parse_mode=ParseMode.HTML
            )
        
        if completed_predictions >= user_config.max_table_rows:
            logging.info(f"[User {user_config.user_id}] 🎯 Sent completed table with {completed_predictions} predictions to {channel}")
    
    async def process_pending_predictions(self, context: ContextTypes.DEFAULT_TYPE, user_config, data):
        """Process pending predictions and check results"""
        if not data:
            return
        
        latest = data[0]
        latest_period = latest.get('issueNumber')
        
        if not latest_period:
            return
        
        # Check all pending predictions for all channels
        for channel in list(user_config.predictions.keys()):
            if channel in user_config.predictions and latest_period in user_config.predictions[channel]:
                prediction = user_config.predictions[channel][latest_period]
                result_number = latest['number']
                result = self.get_big_small(result_number)
                is_win = prediction['choice'] == result
                
                # Update the result
                self.update_prediction_result(user_config, latest_period, is_win)
                await self.send_result(context, user_config, is_win, latest_period, result, channel)
                
                # Update multiplier and price
                if is_win:
                    user_config.current_multiplier = 1
                    user_config.current_price = user_config.base_price
                else:
                    user_config.current_multiplier *= 2
                    user_config.current_price *= 2
                
                # Remove from pending predictions for this channel
                del user_config.predictions[channel][latest_period]
                logging.info(f"[User {user_config.user_id}] Processed result for {latest_period} on {channel}: {'WIN' if is_win else 'LOSE'}")
    
    async def user_prediction_loop(self, context: ContextTypes.DEFAULT_TYPE, user_id):
        """Individual user prediction loop with ZERO DELAY"""
        user_config = self.users[user_id]
        logging.info(f"[User {user_id}] 🚀 Prediction loop started with ZERO DELAY")
        
        last_data_fetch = None
        cached_data = None
        
        while user_config.is_active:
            try:
                # Check subscription (admins don't need subscription)
                if (self.settings.get('subscription_enabled') and 
                    user_id not in self.admin_ids and 
                    not self.subscription_manager.is_subscribed(user_id)):
                    
                    user_config.is_active = False
                    self.save_user_config(user_id)
                    await context.bot.send_message(
                        chat_id=user_id,
                        text="❌ Your subscription has expired! Predictions stopped.\n\nPlease renew to continue."
                    )
                    break
                
                # Fetch data with ZERO caching
                current_time = datetime.now()
                if not last_data_fetch or (current_time - last_data_fetch).total_seconds() > 0:
                    data = await self.fetch_live_data()
                    last_data_fetch = current_time
                    cached_data = data
                else:
                    data = cached_data
                
                if not data:
                    await asyncio.sleep(0)  # ZERO DELAY
                    continue
                
                # Process pending predictions first
                await self.process_pending_predictions(context, user_config, data)
                
                # New prediction - DIFFERENT for each channel
                latest = data[0]
                latest_period = latest.get('issueNumber')
                
                if latest_period and latest_period != user_config.last_processed_period:
                    next_period = self.get_next_period(latest_period)
                    
                    # Send DIFFERENT predictions to each channel
                    for channel in user_config.channels:
                        # Check if we already predicted this period for this channel
                        if (channel in user_config.predictions and 
                            next_period in user_config.predictions[channel]):
                            continue
                        
                        # Generate DIFFERENT prediction for each channel
                        choice = self.analyze_pattern_ai_advanced(user_config, data, channel)
                        self.add_prediction_to_table(user_config, next_period, choice, user_config.current_price)
                        await self.send_prediction(context, user_config, next_period, choice, channel)
                    
                    user_config.last_processed_period = latest_period
                    logging.info(f"[User {user_id}] 🔄 New prediction cycle: {next_period}")
                    
            except Exception as e:
                logging.error(f"[User {user_id}] Loop error: {e}")
                
            await asyncio.sleep(0)  # ZERO DELAY
        
        logging.info(f"[User {user_id}] Prediction loop stopped")
    
    async def subscription_reminder_loop(self, context: ContextTypes.DEFAULT_TYPE):
        """Send reminders for expiring subscriptions"""
        logging.info("🔔 Subscription reminder task started")
        
        while True:
            try:
                await asyncio.sleep(86400)  # 24 hours
                
                for user_id_str, sub_data in self.subscription_manager.subscriptions.items():
                    user_id = int(user_id_str)
                    
                    if sub_data.get('is_trial', False):
                        continue
                    
                    expiry = datetime.fromisoformat(sub_data['expiry'])
                    days_left = (expiry - datetime.now()).days
                    
                    if 1 <= days_left <= 5:
                        try:
                            await self.send_message_with_retry(
                                context, user_id,
                                text=f"⚠️ <b>Subscription Expiry Reminder</b>\n\n"
                                     f"Your subscription will expire in <b>{days_left} days</b>!\n\n"
                                     f"Renew now to continue using the bot without interruption.\n\n"
                                     f"Use /start to renew your subscription.",
                                parse_mode=ParseMode.HTML
                            )
                            logging.info(f"📧 Reminder sent to user {user_id} ({days_left} days left)")
                        except Exception as e:
                            logging.error(f"❌ Failed to send reminder to {user_id}: {e}")
                
            except Exception as e:
                logging.error(f"❌ Reminder loop error: {e}")
                await asyncio.sleep(3600)

    def get_keyboard(self, keyboard_type, is_admin=False, **kwargs):
        """Get inline keyboard markup"""
        if is_admin:
            keyboards = {
                'admin_main': [
                    [InlineKeyboardButton("👤 My Settings", callback_data="user_settings")],
                    [InlineKeyboardButton("👑 Admin Panel", callback_data="admin_panel")],
                    [InlineKeyboardButton("▶️ Start Predictions", callback_data="start_predictions"),
                     InlineKeyboardButton("⏹️ Stop Predictions", callback_data="stop_predictions")]
                ],
                'admin_panel': [
                    [InlineKeyboardButton("📊 All Users Stats", callback_data="admin_all_stats")],
                    [InlineKeyboardButton("🎮 Control All Users", callback_data="admin_control_all")],
                    [InlineKeyboardButton("📢 Broadcast", callback_data="admin_broadcast")],
                    [InlineKeyboardButton("💳 Subscription Control", callback_data="admin_subscription")],
                    [InlineKeyboardButton("⚙️ Bot Settings", callback_data="admin_bot_settings")],
                    [InlineKeyboardButton("👥 User Management", callback_data="admin_user_mgmt")],
                    [InlineKeyboardButton("🔙 Back", callback_data="admin_main")]
                ],
                'admin_control_all': [
                    [InlineKeyboardButton("▶️ Start All Users", callback_data="admin_start_all")],
                    [InlineKeyboardButton("⏹️ Stop All Users", callback_data="admin_stop_all")],
                    [InlineKeyboardButton("🔄 Restart All Users", callback_data="admin_restart_all")],
                    [InlineKeyboardButton("🔙 Back", callback_data="admin_panel")]
                ],
                'admin_subscription': [
                    [InlineKeyboardButton("➕ Add Subscription", callback_data="admin_add_sub")],
                    [InlineKeyboardButton("➕ Add Sub (Custom Days)", callback_data="admin_add_sub_custom")],
                    [InlineKeyboardButton("📋 List Subscriptions", callback_data="admin_list_subs")],
                    [InlineKeyboardButton("🚫 Remove Subscription", callback_data="admin_remove_sub")],
                    [InlineKeyboardButton("🔙 Back", callback_data="admin_panel")]
                ],
                'admin_bot_settings': [
                    [InlineKeyboardButton("📢 Set Mandatory Channel", callback_data="admin_set_channel")],
                    [InlineKeyboardButton("💰 Set Subscription Price", callback_data="admin_set_price")],
                    [InlineKeyboardButton("💳 Set UPI ID", callback_data="admin_set_upi")],
                    [InlineKeyboardButton("🔄 Toggle Subscription", callback_data="admin_toggle_sub")],
                    [InlineKeyboardButton("🔙 Back", callback_data="admin_panel")]
                ],
                'admin_user_mgmt': [
                    [InlineKeyboardButton("📋 List All Users", callback_data="admin_list_users")],
                    [InlineKeyboardButton("🔍 View User Details", callback_data="admin_view_user")],
                    [InlineKeyboardButton("➕ Add Admin", callback_data="admin_add_admin")],
                    [InlineKeyboardButton("📋 List Admins", callback_data="admin_list_admins")],
                    [InlineKeyboardButton("🗑️ Clear User Data", callback_data="admin_clear_user_data")],
                    [InlineKeyboardButton("🔙 Back", callback_data="admin_panel")]
                ]
            }
        else:
            keyboards = {}
        
        # Common keyboards
        keyboards.update({
            'main': [
                [InlineKeyboardButton("⚙️ Settings", callback_data="user_settings")],
                [InlineKeyboardButton("▶️ Start Predictions", callback_data="start_predictions"),
                 InlineKeyboardButton("⏹️ Stop Predictions", callback_data="stop_predictions")],
                [InlineKeyboardButton("📊 My Stats", callback_data="user_stats")],
                [InlineKeyboardButton("💳 My Subscription", callback_data="user_subscription")],
                [InlineKeyboardButton("🔄 Renew Subscription", callback_data="renew_subscription")]
            ],
            'channel_join': [
                [InlineKeyboardButton("📢 Join Our Channel", url=f"https://t.me/{self.settings.get('mandatory_channel', 'YourChannel').replace('@', '')}")],
                [InlineKeyboardButton("✅ I Have Joined", callback_data="check_membership")]
            ],
            'subscription_choice': [
                [InlineKeyboardButton("🎁 Start Free Trial (1 Day)", callback_data="start_trial")],
                [InlineKeyboardButton("💳 Buy Subscription", callback_data="buy_subscription")],
                [InlineKeyboardButton("🔙 Back", callback_data="main_menu")]
            ],
            'subscription_payment': [
                [InlineKeyboardButton("💳 Pay via UPI", callback_data="pay_upi")],
                [InlineKeyboardButton("📞 Contact Admin", url=f"tg://user?id={self.admin_ids[0]}")],
                [InlineKeyboardButton("🔙 Back", callback_data="main_menu")]
            ],
            'user_settings': [
                [InlineKeyboardButton("📢 Manage Channels", callback_data="manage_channels")],
                [InlineKeyboardButton("🔗 Edit Register Link", callback_data="edit_link")],
                [InlineKeyboardButton("💰 Set Base Price", callback_data="set_base_price")],
                [InlineKeyboardButton("🖼️ Set Win/Loss Media", callback_data="set_media")],
                [InlineKeyboardButton("🎨 Banner Settings", callback_data="banner_settings")],
                [InlineKeyboardButton("📊 Toggle Table Format", callback_data="toggle_table_format")],
                [InlineKeyboardButton("🔙 Back", callback_data="main_menu")]
            ],
            'manage_channels': [
                [InlineKeyboardButton("➕ Add Channel", callback_data="add_channel")],
                [InlineKeyboardButton("➖ Remove Channel", callback_data="remove_channel")],
                [InlineKeyboardButton("📋 List Channels", callback_data="list_channels")],
                [InlineKeyboardButton("🔙 Back", callback_data="user_settings")]
            ],
            'set_media': [
                [InlineKeyboardButton("🖼️ Set Win Media", callback_data="set_win_media")],
                [InlineKeyboardButton("🖼️ Set Loss Media", callback_data="set_loss_media")],
                [InlineKeyboardButton("🔙 Back", callback_data="user_settings")]
            ],
            'banner_settings': [
                [InlineKeyboardButton("🔄 Change Banner", callback_data="change_banner")],
                [InlineKeyboardButton("🔙 Back", callback_data="user_settings")]
            ],
            'templates': [
                [InlineKeyboardButton("📊 Toggle Table Format", callback_data="toggle_table_format")],
                [InlineKeyboardButton("🔙 Back", callback_data="user_settings")]
            ]
        })
        
        return InlineKeyboardMarkup(keyboards.get(keyboard_type, keyboards['main']))
    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Start command handler"""
        user_id = update.effective_user.id
        is_admin = user_id in self.admin_ids
        
        # Start reminder task once
        if not self.reminder_task_started:
            self.reminder_task_started = True
            asyncio.create_task(self.subscription_reminder_loop(context))
            logging.info("✅ Reminder task scheduled")
        
        # Check channel membership (admins are exempt)
        if not is_admin and self.settings.get('mandatory_channel'):
            is_member = await self.check_channel_membership(context, user_id, self.settings['mandatory_channel'])
            if not is_member:
                await update.message.reply_text(
                    f"👋 Welcome {update.effective_user.first_name}!\n\n"
                    f"📢 To use this bot, you must join our official channel first:\n"
                    f"{self.settings['mandatory_channel']}\n\n"
                    f"Click the button below to join, then click 'I Have Joined' to verify.",
                    reply_markup=self.get_keyboard('channel_join')
                )
                return
        
        # Check subscription (admins don't need subscription)
        if not is_admin and self.settings.get('subscription_enabled'):
            if not self.subscription_manager.is_subscribed(user_id):
                price = self.settings.get('subscription_price', 499)
                days = self.settings.get('subscription_days', 30)
                trial_days = self.settings.get('trial_days', 1)
                
                user_id_str = str(user_id)
                had_trial = user_id_str in self.subscription_manager.subscriptions
                
                if had_trial:
                    await update.message.reply_text(
                        f"👋 Welcome back {update.effective_user.first_name}!\n\n"
                        f"💳 <b>Premium Subscription Required</b>\n\n"
                        f"To continue using our AI prediction system:\n\n"
                        f"💰 Price: ₹{price}\n"
                        f"⏱ Duration: {days} days\n"
                        f"🎯 Features: AI Predictions, Multiple Channels\n\n"
                        f"Choose your payment method below:",
                        parse_mode=ParseMode.HTML,
                        reply_markup=self.get_keyboard('subscription_payment')
                    )
                else:
                    await update.message.reply_text(
                        f"👋 Welcome {update.effective_user.first_name}!\n\n"
                        f"💳 <b>Subscription Options</b>\n\n"
                        f"🎁 <b>Free Trial:</b> {trial_days} day (First time users only)\n"
                        f"💰 <b>Premium Subscription:</b> ₹{price} for {days} days\n\n"
                        f"Choose your preferred option below:",
                        parse_mode=ParseMode.HTML,
                        reply_markup=self.get_keyboard('subscription_choice')
                    )
                return
        
        # Regular start
        user_config = self.get_or_create_user(user_id)
        
        welcome_text = f"👋 Welcome {update.effective_user.first_name}!\n\n"
        if is_admin:
            welcome_text += "👑 <b>Administrator Access Granted</b>\n\n"
        
        if self.subscription_manager.is_subscribed(user_id):
            days_left = self.subscription_manager.days_remaining(user_id)
            is_trial = self.subscription_manager.is_trial(user_id)
            sub_type = "Trial" if is_trial else "Premium"
            welcome_text += f"✅ <b>{sub_type} Subscription Active</b> ({days_left} days remaining)\n\n"
        
        welcome_text += "Please select an option from the menu below:"
        
        keyboard_type = 'admin_main' if is_admin else 'main'
        await update.message.reply_text(
            welcome_text,
            parse_mode=ParseMode.HTML,
            reply_markup=self.get_keyboard(keyboard_type, is_admin)
        )

    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle callback queries"""
        query = update.callback_query
        await query.answer()
        
        user_id = query.from_user.id
        chat_id = query.message.chat_id
        data = query.data
        is_admin = user_id in self.admin_ids
        
        user_config = self.get_or_create_user(user_id)
        
        # NEW: Renew subscription
        if data == 'renew_subscription':
            price = self.settings.get('subscription_price', 499)
            days = self.settings.get('subscription_days', 30)
            
            await query.edit_message_text(
                f"🔄 <b>Renew Subscription</b>\n\n"
                f"💰 Price: ₹{price}\n"
                f"⏱ Duration: {days} days\n"
                f"🎯 Features: AI Predictions, Multiple Channels\n\n"
                f"Choose your payment method:",
                parse_mode=ParseMode.HTML,
                reply_markup=self.get_keyboard('subscription_payment')
            )
            return
        
        # Check membership callback
        if data == 'check_membership':
            is_member = await self.check_channel_membership(context, user_id, self.settings['mandatory_channel'])
            if is_member:
                if self.settings.get('subscription_enabled') and not self.subscription_manager.is_subscribed(user_id):
                    price = self.settings.get('subscription_price', 499)
                    days = self.settings.get('subscription_days', 30)
                    trial_days = self.settings.get('trial_days', 1)
                    
                    user_id_str = str(user_id)
                    had_trial = user_id_str in self.subscription_manager.subscriptions
                    
                    if had_trial:
                        await query.edit_message_text(
                            f"✅ Channel verification successful!\n\n"
                            f"💳 <b>Activate Premium Subscription</b>\n\n"
                            f"💰 Price: ₹{price}\n"
                            f"⏱ Duration: {days} days\n\n"
                            f"Choose your payment method:",
                            parse_mode=ParseMode.HTML,
                            reply_markup=self.get_keyboard('subscription_payment')
                        )
                    else:
                        await query.edit_message_text(
                            f"✅ Channel verification successful!\n\n"
                            f"💳 <b>Choose Your Plan</b>\n\n"
                            f"🎁 <b>Free Trial:</b> {trial_days} day\n"
                            f"💰 <b>Premium Subscription:</b> ₹{price} for {days} days\n\n"
                            f"Select your preferred option:",
                            parse_mode=ParseMode.HTML,
                            reply_markup=self.get_keyboard('subscription_choice')
                        )
                else:
                    keyboard_type = 'admin_main' if is_admin else 'main'
                    await query.edit_message_text(
                        "✅ Verification successful! Welcome to our AI prediction system!",
                        reply_markup=self.get_keyboard(keyboard_type, is_admin)
                    )
            else:
                await query.answer("❌ Please join our channel first to use the bot!", show_alert=True)
        
        # Trial activation
        elif data == 'start_trial':
            trial_days = self.settings.get('trial_days', 1)
            expiry = self.subscription_manager.add_trial(user_id, trial_days)
            
            if expiry:
                await query.edit_message_text(
                    f"🎉 <b>Free Trial Activated Successfully!</b>\n\n"
                    f"Your {trial_days}-day free trial has been activated.\n\n"
                    f"📅 Expires on: {expiry.strftime('%d %B %Y')}\n"
                    f"🎯 Features: AI Predictions, Multiple Channels\n\n"
                    f"Enjoy all premium features! 🚀",
                    parse_mode=ParseMode.HTML,
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🚀 Start Using Bot", callback_data="main_menu")]])
                )
            else:
                await query.edit_message_text(
                    "❌ You have already used your free trial! Please purchase a premium subscription.",
                    reply_markup=self.get_keyboard('subscription_payment')
                )
        
        # Buy subscription
        elif data == 'buy_subscription':
            price = self.settings.get('subscription_price', 499)
            days = self.settings.get('subscription_days', 30)
            
            await query.edit_message_text(
                f"💳 <b>Premium Subscription</b>\n\n"
                f"💰 Price: ₹{price}\n"
                f"⏱ Duration: {days} days\n"
                f"🎯 Features: AI Predictions, Multiple Channels\n\n"
                f"Choose your payment method:",
                parse_mode=ParseMode.HTML,
                reply_markup=self.get_keyboard('subscription_payment')
            )
        
        # Payment callbacks
        elif data == 'pay_upi':
            price = self.settings.get('subscription_price', 499)
            qr_path = self.generate_upi_qr(price)
            
            upi_text = f"""
💳 <b>UPI Payment Instructions</b>

💰 <b>Amount:</b> ₹{price}
📱 <b>UPI ID:</b> <code>{self.settings.get('payment_upi')}</code>

📋 <b>Payment Steps:</b>
1. Scan the QR code below
2. The amount will be auto-filled
3. Complete the payment securely
4. Send payment screenshot to admin

👨‍💼 <b>Admin Contact: @aviii56 </b> 
"""
            
            # NEW: Create keyboard with contact button
            contact_keyboard = InlineKeyboardMarkup([
                [InlineKeyboardButton("📞 Contact Admin", url=f"tg://user?id={self.admin_ids[0]}")],
                [InlineKeyboardButton("🔙 Back", callback_data="subscription_payment")]
            ])
            
            with open(qr_path, 'rb') as photo:
                await context.bot.send_photo(
                    chat_id=chat_id,
                    photo=photo,
                    caption=upi_text,
                    parse_mode=ParseMode.HTML,
                    reply_markup=contact_keyboard
                )
            
            try:
                os.remove(qr_path)
            except:
                pass
        
        # Subscription info
        elif data == 'user_subscription':
            if self.subscription_manager.is_subscribed(user_id):
                expiry = self.subscription_manager.get_expiry(user_id)
                days_left = self.subscription_manager.days_remaining(user_id)
                is_trial = self.subscription_manager.is_trial(user_id)
                sub_type = "Free Trial" if is_trial else "Premium Subscription"
                
                sub_text = f"""
💳 <b>Your Subscription Details</b>

✅ <b>Status:</b> Active
🎯 <b>Type:</b> {sub_type}
📅 <b>Expires on:</b> {expiry.strftime('%d %B %Y')}
⏱ <b>Days Remaining:</b> {days_left} days

📢 You will receive automatic reminders 5 days before expiry.
"""
            else:
                sub_text = """
💳 <b>Your Subscription Status</b>

❌ <b>Status:</b> Expired / Not Active

💡 Use /start to activate your subscription and access premium features.
"""
            
            await query.edit_message_text(
                sub_text,
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔄 Renew", callback_data="renew_subscription"), InlineKeyboardButton("🔙 Back", callback_data="main_menu")]])
            )
        
        # Main menus
        elif data == 'main_menu' or data == 'admin_main':
            keyboard_type = 'admin_main' if is_admin else 'main'
            await query.edit_message_text(
                "👋 Main Menu - AI Prediction System",
                reply_markup=self.get_keyboard(keyboard_type, is_admin)
            )
        
        # Start/Stop predictions
        elif data == 'start_predictions':
            # Check subscription (admins are exempt)
            if not is_admin and self.settings.get('subscription_enabled'):
                if not self.subscription_manager.is_subscribed(user_id):
                    await query.edit_message_text("❌ Your subscription has expired! Please renew to start predictions.")
                    return
            
            if user_config.is_active:
                await query.edit_message_text("⚠️ Predictions are already running!")
                return
            
            if not user_config.channels:
                await query.edit_message_text("❌ Please add at least one channel first in Settings!")
                return
            
            user_config.reset_state()
            user_config.is_active = True
            self.save_user_config(user_id)
            
            asyncio.create_task(self.user_prediction_loop(context, user_id))
            
            await query.edit_message_text(
                "🎉 <b>AI Predictions Started Successfully!</b>\n\n"
                f"• 🎯 Multiplier: 1x\n"
                f"• 💰 Base Price: ₹{user_config.base_price}\n"
                f"• 📢 Channels: {len(user_config.channels)}\n\n"
                f"<i>AI system is now analyzing patterns and sending predictions...</i>",
                parse_mode=ParseMode.HTML
            )
        
        elif data == 'stop_predictions':
            if not user_config.is_active:
                await query.edit_message_text("⚠️ Predictions are not currently running!")
                return
            
            user_config.is_active = False
            self.save_user_config(user_id)
            await query.edit_message_text("⏹️ Predictions stopped successfully!")
        
        # User stats
        elif data == 'user_stats':
            status = "🟢 Active" if user_config.is_active else "🔴 Inactive"
            banner_status = "✅ Custom" if os.path.exists(user_config.banner_image) else "📁 Default"
            
            if self.subscription_manager.is_subscribed(user_id):
                is_trial = self.subscription_manager.is_trial(user_id)
                sub_status = "🎁 Trial" if is_trial else "✅ Premium"
            else:
                sub_status = "❌ Expired"
            
            stats_text = f"""
📊 <b>Your Statistics</b>

🎯 <b>Status:</b> {status}
💳 <b>Subscription:</b> {sub_status}
📢 <b>Channels:</b> {len(user_config.channels)}
💰 <b>Base Price:</b> ₹{user_config.base_price}
🚀 <b>Current Multiplier:</b> {user_config.current_multiplier}x
🎨 <b>Banner:</b> {banner_status}
📈 <b>Total Predictions:</b> {user_config.table_counter}
✅ <b>Consecutive Wins:</b> {user_config.consecutive_wins}
❌ <b>Consecutive Losses:</b> {user_config.consecutive_losses}
📋 <b>Current Table Size:</b> {len(user_config.prediction_table)}/{user_config.max_table_rows}
"""
            await query.edit_message_text(
                stats_text,
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="main_menu")]])
            )
        
        # Continue with other handlers...
        else:
            await self.handle_callback_part2(query, context, user_id, chat_id, data, is_admin, user_config)
    
    async def handle_callback_part2(self, query, context, user_id, chat_id, data, is_admin, user_config):
        """Handle callback queries - PART 2"""
        
        # Settings
        if data == 'user_settings':
            await query.edit_message_text(
                "⚙️ <b>Configuration Settings</b>\n\nCustomize your prediction system:",
                parse_mode=ParseMode.HTML,
                reply_markup=self.get_keyboard('user_settings')
            )
        
        # Channel management
        elif data == 'manage_channels':
            channels_list = '\n'.join([f"• {ch}" for ch in user_config.channels]) if user_config.channels else "No channels added yet"
            await query.edit_message_text(
                f"📢 <b>Your Channels</b>\n\n{channels_list}\n\nManage your channels:",
                parse_mode=ParseMode.HTML,
                reply_markup=self.get_keyboard('manage_channels')
            )
        
        elif data == 'add_channel':
            self.user_state[chat_id] = 'awaiting_add_channel'
            await query.edit_message_text(
                "➕ <b>Add Channel</b>\n\nSend channel username or ID:\n\n• Example: @mychannel\n• Example: -1001234567890\n\nPlease ensure the bot is admin in your channel.",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="manage_channels")]])
            )
        
        elif data == 'remove_channel':
            if not user_config.channels:
                await query.edit_message_text("❌ No channels to remove!")
                return
            
            self.user_state[chat_id] = 'awaiting_remove_channel'
            channels_list = '\n'.join([f"{i+1}. {ch}" for i, ch in enumerate(user_config.channels)])
            await query.edit_message_text(
                f"➖ <b>Remove Channel</b>\n\nSend the number of channel to remove:\n\n{channels_list}",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="manage_channels")]])
            )
        
        elif data == 'list_channels':
            channels_list = '\n'.join([f"• {ch}" for ch in user_config.channels]) if user_config.channels else "No channels added yet"
            await query.edit_message_text(
                f"📋 <b>Your Active Channels</b>\n\n{channels_list}",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="manage_channels")]])
            )
        
        # Edit link
        elif data == 'edit_link':
            self.user_state[chat_id] = 'awaiting_link'
            await query.edit_message_text(
                f"🔗 <b>Edit Registration Link</b>\n\nCurrent: {user_config.register_link}\n\nSend new registration link:",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="user_settings")]])
            )
        
        # Base price
        elif data == 'set_base_price':
            self.user_state[chat_id] = 'awaiting_base_price'
            await query.edit_message_text(
                f"💰 <b>Set Base Price</b>\n\nCurrent: ₹{user_config.base_price}\n\nSend new base price:",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="user_settings")]])
            )
        
        # Banner settings
        elif data == 'banner_settings':
            banner_status = "✅ Custom" if os.path.exists(user_config.banner_image) else "📁 Default"
            banner_path = user_config.banner_image if os.path.exists(user_config.banner_image) else self.default_banner
            
            if os.path.exists(banner_path):
                with open(banner_path, 'rb') as photo:
                    await context.bot.send_photo(
                        chat_id=chat_id,
                        photo=photo,
                        caption=f"🎨 <b>Current Banner</b>\n\nStatus: {banner_status}",
                        parse_mode=ParseMode.HTML
                    )
            
            await query.edit_message_text(
                "🎨 <b>Banner Settings</b>\n\nCustomize your prediction table banner:",
                parse_mode=ParseMode.HTML,
                reply_markup=self.get_keyboard('banner_settings')
            )
        
        elif data == 'change_banner':
            self.user_state[chat_id] = 'awaiting_banner'
            
            guide = """
🎨 <b>Change Banner - Instructions</b>

📋 <b>Steps to Change Banner:</b>
1. Save current banner (shown above)
2. Open any image editor or ChatGPT
3. Upload and customize the banner
4. Download the edited version
5. Send it back here

⚙️ <b>Banner Requirements:</b>
• Size: 940x480 pixels (Recommended)
• Format: JPG or PNG
• Maximum Size: 5MB

💡 <i>Send your new banner image or use /cancel to abort</i>
"""
            await query.edit_message_text(
                guide,
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Cancel", callback_data="banner_settings")]])
            )
        
        # Media settings
        elif data == 'set_media':
            await query.edit_message_text(
                "🖼️ <b>Media Settings</b>\n\nSet custom animations for win/loss results:",
                parse_mode=ParseMode.HTML,
                reply_markup=self.get_keyboard('set_media')
            )
        
        elif data == 'set_win_media':
            self.user_state[chat_id] = 'awaiting_win_media'
            await query.edit_message_text(
                "🎉 <b>Set Win Animation</b>\n\nSend a GIF or Sticker for WIN results:\n\nUse /clear to remove current media",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="set_media")]])
            )
        
        elif data == 'set_loss_media':
            self.user_state[chat_id] = 'awaiting_loss_media'
            await query.edit_message_text(
                "😔 <b>Set Loss Animation</b>\n\nSend a GIF or Sticker for LOSS results:\n\nUse /clear to remove current media",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="set_media")]])
            )
        
        # Templates - REMOVED template editing options
        elif data == 'templates':
            await query.edit_message_text(
                "📝 <b>Message Templates</b>\n\nCustomize your prediction messages:",
                parse_mode=ParseMode.HTML,
                reply_markup=self.get_keyboard('templates')
            )
        
        # Toggle table format
        elif data == 'toggle_table_format':
            user_config.use_table_format = not user_config.use_table_format
            self.save_user_config(user_id)
            status = "Enabled" if user_config.use_table_format else "Disabled"
            await query.edit_message_text(
                f"✅ Table format: <b>{status}</b>",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="templates")]])
            )
        
        # Continue with admin handlers
        else:
            await self.handle_admin_callbacks(query, context, user_id, chat_id, data, is_admin)
    
    async def handle_admin_callbacks(self, query, context, user_id, chat_id, data, is_admin):
        """Handle admin callback queries"""
        
        if not is_admin:
            return
        
        # Admin panel
        if data == 'admin_panel':
            await query.edit_message_text(
                "👑 <b>Administrator Control Panel</b>\n\nManage system-wide settings and users:",
                parse_mode=ParseMode.HTML,
                reply_markup=self.get_keyboard('admin_panel', is_admin=True)
            )
        
        elif data == 'admin_all_stats':
            total_users = len(self.users)
            active_users = sum(1 for u in self.users.values() if u.is_active)
            total_subs = len([uid for uid in self.users.keys() if self.subscription_manager.is_subscribed(uid)])
            trial_users = len([uid for uid in self.users.keys() if self.subscription_manager.is_trial(uid) and self.subscription_manager.is_subscribed(uid)])
            
            stats = f"""
👑 <b>System Statistics</b>

👥 <b>Total Users:</b> {total_users}
🎯 <b>Active Users:</b> {active_users}
💳 <b>Subscribed Users:</b> {total_subs}
🎁 <b>Trial Users:</b> {trial_users}
👨‍💼 <b>Admins:</b> {len(self.admin_ids)}

📊 <b>Currently Active Users:</b>
"""
            active_found = False
            for uid, uconf in self.users.items():
                if uconf.is_active:
                    stats += f"\n• User {uid}: {len(uconf.channels)} channels, {uconf.table_counter} predictions"
                    active_found = True
            
            if not active_found:
                stats += "\n• No active users at the moment"
            
            await query.edit_message_text(
                stats,
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_panel")]])
            )
        
        elif data == 'admin_control_all':
            await query.edit_message_text(
                "🎮 <b>Control All Users</b>\n\nManage predictions for all users:",
                parse_mode=ParseMode.HTML,
                reply_markup=self.get_keyboard('admin_control_all', is_admin=True)
            )
        
        elif data == 'admin_start_all':
            started = 0
            for uid, uconf in self.users.items():
                if not uconf.is_active and uconf.channels:
                    # Check subscription for non-admin users only
                    if uid not in self.admin_ids and self.settings.get('subscription_enabled'):
                        if not self.subscription_manager.is_subscribed(uid):
                            continue
                    
                    uconf.reset_state()
                    uconf.is_active = True
                    self.save_user_config(uid)
                    asyncio.create_task(self.user_prediction_loop(context, uid))
                    started += 1
            
            await query.edit_message_text(
                f"✅ Started predictions for <b>{started} users</b>!",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_control_all")]])
            )
        
        elif data == 'admin_stop_all':
            stopped = 0
            for uid, uconf in self.users.items():
                if uconf.is_active:
                    uconf.is_active = False
                    self.save_user_config(uid)
                    stopped += 1
            
            await query.edit_message_text(
                f"⏹️ Stopped predictions for <b>{stopped} users</b>!",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_control_all")]])
            )
        
        elif data == 'admin_restart_all':
            restarted = 0
            for uid, uconf in self.users.items():
                if uconf.is_active and uconf.channels:
                    uconf.reset_state()
                    self.save_user_config(uid)
                    restarted += 1
            
            await query.edit_message_text(
                f"🔄 Restarted <b>{restarted} users</b>!",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_control_all")]])
            )
        
        # Broadcast
        elif data == 'admin_broadcast':
            self.user_state[chat_id] = 'awaiting_broadcast'
            await query.edit_message_text(
                "📢 <b>Broadcast Message</b>\n\nSend the message you want to broadcast to all users:",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_panel")]])
            )
        
        # Subscription control
        elif data == 'admin_subscription':
            await query.edit_message_text(
                "💳 <b>Subscription Management</b>\n\nManage user subscriptions:",
                parse_mode=ParseMode.HTML,
                reply_markup=self.get_keyboard('admin_subscription', is_admin=True)
            )
        
        elif data == 'admin_add_sub':
            self.user_state[chat_id] = 'awaiting_add_sub'
            await query.edit_message_text(
                "➕ <b>Add Subscription</b>\n\nSend User ID to add subscription:",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_subscription")]])
            )
        
        elif data == 'admin_add_sub_custom':
            self.user_state[chat_id] = 'awaiting_add_sub_custom'
            await query.edit_message_text(
                "➕ <b>Add Custom Subscription</b>\n\nSend UserID:Days (format: 123456789:30):",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_subscription")]])
            )
        
        elif data == 'admin_list_subs':
            active_subs = []
            expired_subs = []
            
            for uid_str, sub_data in self.subscription_manager.subscriptions.items():
                user_id_int = int(uid_str)
                expiry = datetime.fromisoformat(sub_data['expiry'])
                days_left = (expiry - datetime.now()).days
                is_trial = sub_data.get('is_trial', False)
                sub_type = "🎁 Trial" if is_trial else "💳 Premium"
                
                sub_info = f"{sub_type} User {uid_str}: {days_left} days left"
                
                if days_left > 0:
                    active_subs.append(sub_info)
                else:
                    expired_subs.append(f"❌ Expired: {sub_info}")
            
            subs_text = "📋 <b>Active Subscriptions</b>\n\n"
            
            if active_subs:
                subs_text += "\n".join(active_subs)
            else:
                subs_text += "No active subscriptions\n"
            
            if expired_subs:
                subs_text += "\n\n<b>Expired Subscriptions:</b>\n" + "\n".join(expired_subs)
            
            await query.edit_message_text(
                subs_text,
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_subscription")]])
            )
        
        elif data == 'admin_remove_sub':
            self.user_state[chat_id] = 'awaiting_remove_sub'
            await query.edit_message_text(
                "🚫 <b>Remove Subscription</b>\n\nSend User ID to remove subscription:",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_subscription")]])
            )
        
        # Bot settings
        elif data == 'admin_bot_settings':
            await query.edit_message_text(
                "⚙️ <b>Bot Settings</b>\n\nConfigure system-wide settings:",
                parse_mode=ParseMode.HTML,
                reply_markup=self.get_keyboard('admin_bot_settings', is_admin=True)
            )
        
        elif data == 'admin_set_channel':
            self.user_state[chat_id] = 'awaiting_set_channel'
            await query.edit_message_text(
                f"📢 <b>Set Mandatory Channel</b>\n\nCurrent: {self.settings.get('mandatory_channel')}\n\nSend new channel username:",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_bot_settings")]])
            )
        
        elif data == 'admin_set_price':
            self.user_state[chat_id] = 'awaiting_set_price'
            await query.edit_message_text(
                f"💰 <b>Set Subscription Price</b>\n\nCurrent: ₹{self.settings.get('subscription_price')}\n\nSend new price:",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_bot_settings")]])
            )
        
        elif data == 'admin_set_upi':
            self.user_state[chat_id] = 'awaiting_set_upi'
            await query.edit_message_text(
                f"💳 <b>Set UPI ID</b>\n\nCurrent: {self.settings.get('payment_upi')}\n\nSend new UPI ID:",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_bot_settings")]])
            )
        
        elif data == 'admin_toggle_sub':
            self.settings['subscription_enabled'] = not self.settings.get('subscription_enabled', True)
            self.save_settings()
            status = "Enabled" if self.settings['subscription_enabled'] else "Disabled"
            await query.edit_message_text(
                f"✅ Subscription system: <b>{status}</b>",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_bot_settings")]])
            )
        
        # User management
        elif data == 'admin_user_mgmt':
            await query.edit_message_text(
                "👥 <b>User Management</b>\n\nManage users and administrators:",
                parse_mode=ParseMode.HTML,
                reply_markup=self.get_keyboard('admin_user_mgmt', is_admin=True)
            )
        
        elif data == 'admin_list_users':
            user_list = "📋 <b>All Users</b>\n\n"
            for uid, uconf in self.users.items():
                status = "🟢" if uconf.is_active else "🔴"
                
                if self.subscription_manager.is_subscribed(uid):
                    is_trial = self.subscription_manager.is_trial(uid)
                    sub = "🎁" if is_trial else "✅"
                else:
                    sub = "❌"
                
                user_list += f"{status} {sub} User {uid}: {len(uconf.channels)} channels\n"
            
            await query.edit_message_text(
                user_list,
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_user_mgmt")]])
            )
        
        elif data == 'admin_view_user':
            self.user_state[chat_id] = 'awaiting_view_user'
            await query.edit_message_text(
                "🔍 <b>View User Details</b>\n\nSend User ID:",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_user_mgmt")]])
            )
        
        elif data == 'admin_add_admin':
            self.user_state[chat_id] = 'awaiting_add_admin'
            await query.edit_message_text(
                "➕ <b>Add Administrator</b>\n\nSend User ID to add as admin:",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_user_mgmt")]])
            )
        
        elif data == 'admin_list_admins':
            admins_list = "📋 <b>Administrators</b>\n\n"
            for aid in self.admin_ids:
                admins_list += f"• <code>{aid}</code>\n"
            
            await query.edit_message_text(
                admins_list,
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_user_mgmt")]])
            )
        
        # NEW: Clear user data
        elif data == 'admin_clear_user_data':
            self.user_state[chat_id] = 'awaiting_clear_user_data'
            await query.edit_message_text(
                "🗑️ <b>Clear User Data</b>\n\nSend User ID to clear all data (channels, settings, predictions):",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_user_mgmt")]])
            )
    
    async def handle_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle user messages"""
        user_id = update.effective_user.id
        chat_id = update.effective_chat.id
        message = update.message
        text = message.text
        is_admin = user_id in self.admin_ids
        
        user_config = self.get_or_create_user(user_id)
        
        if chat_id not in self.user_state:
            return
        
        state = self.user_state[chat_id]
        
        # Broadcast
        if state == 'awaiting_broadcast' and is_admin:
            success = 0
            failed = 0
            
            for uid in self.users.keys():
                try:
                    if message.photo:
                        await message.copy_to(chat_id=uid)
                    else:
                        await context.bot.send_message(chat_id=uid, text=text, parse_mode=ParseMode.HTML)
                    success += 1
                except Exception as e:
                    failed += 1
            
            await message.reply_text(f"✅ Broadcast completed!\n\nSuccess: {success}\nFailed: {failed}")
            del self.user_state[chat_id]
        
        # Channel management
        elif state == 'awaiting_add_channel' and text:
            if text.startswith('@') or text.startswith('-100'):
                if text not in user_config.channels:
                    user_config.channels.append(text)
                    self.save_user_config(user_id)
                    await message.reply_text(f"✅ Channel {text} added successfully!")
                else:
                    await message.reply_text("⚠️ Channel already exists in your list!")
            else:
                await message.reply_text("❌ Channel must start with @ or -100 for channel IDs")
            del self.user_state[chat_id]
        
        elif state == 'awaiting_remove_channel' and text and text.isdigit():
            idx = int(text) - 1
            if 0 <= idx < len(user_config.channels):
                removed = user_config.channels.pop(idx)
                self.save_user_config(user_id)
                await message.reply_text(f"✅ Channel {removed} removed successfully!")
            else:
                await message.reply_text("❌ Invalid channel number!")
            del self.user_state[chat_id]
        
        # Link
        elif state == 'awaiting_link' and text:
            user_config.register_link = text
            self.save_user_config(user_id)
            await message.reply_text("✅ Registration link updated successfully!")
            del self.user_state[chat_id]
        
        # Base price
        elif state == 'awaiting_base_price' and text and text.isdigit():
            user_config.base_price = int(text)
            if not user_config.is_active:
                user_config.current_price = user_config.base_price
            self.save_user_config(user_id)
            await message.reply_text("✅ Base price updated successfully!")
            del self.user_state[chat_id]
        
        # Banner
        elif state == 'awaiting_banner':
            if message.photo:
                photo = message.photo[-1]
                photo_file = await photo.get_file()
                await photo_file.download_to_drive(user_config.banner_image)
                self.save_user_config(user_id)
                await message.reply_text("✅ Banner updated successfully!")
                del self.user_state[chat_id]
            elif text and text == '/cancel':
                await message.reply_text("❌ Banner change cancelled")
                del self.user_state[chat_id]
        
        # REMOVED: Template editing handlers
        
        # Win media
        elif state == 'awaiting_win_media':
            if message.animation or message.sticker:
                media_id = message.animation.file_id if message.animation else message.sticker.file_id
                user_config.win_media_id = media_id
                self.save_user_config(user_id)
                await message.reply_text("✅ Win animation updated successfully!")
                del self.user_state[chat_id]
            elif text and text == '/clear':
                user_config.win_media_id = None
                self.save_user_config(user_id)
                await message.reply_text("✅ Win animation cleared!")
                del self.user_state[chat_id]
        
        # Loss media
        elif state == 'awaiting_loss_media':
            if message.animation or message.sticker:
                media_id = message.animation.file_id if message.animation else message.sticker.file_id
                user_config.lose_media_id = media_id
                self.save_user_config(user_id)
                await message.reply_text("✅ Loss animation updated successfully!")
                del self.user_state[chat_id]
            elif text and text == '/clear':
                user_config.lose_media_id = None
                self.save_user_config(user_id)
                await message.reply_text("✅ Loss animation cleared!")
                del self.user_state[chat_id]
        
        # Admin: Add subscription
        elif state == 'awaiting_add_sub' and is_admin and text and text.isdigit():
            target_user = int(text)
            days = self.settings.get('subscription_days', 30)
            expiry = self.subscription_manager.add_subscription(target_user, days)
            await message.reply_text(f"✅ Subscription added for user {target_user} for {days} days (expires: {expiry.strftime('%d %B %Y')})")
            del self.user_state[chat_id]
        
        # Admin: Add subscription with custom days
        elif state == 'awaiting_add_sub_custom' and is_admin and text:
            try:
                if ':' in text:
                    user_id_str, days_str = text.split(':', 1)
                    target_user = int(user_id_str.strip())
                    days = int(days_str.strip())
                    
                    if days <= 0:
                        await message.reply_text("❌ Days must be a positive number!")
                        return
                    
                    expiry = self.subscription_manager.add_subscription(target_user, days)
                    await message.reply_text(f"✅ Custom subscription added for user {target_user} for {days} days (expires: {expiry.strftime('%d %B %Y')})")
                else:
                    await message.reply_text("❌ Invalid format! Use: UserID:Days (e.g., 123456789:45)")
                    return
            except ValueError:
                await message.reply_text("❌ Invalid format! Use: UserID:Days (e.g., 123456789:45)")
            except Exception as e:
                await message.reply_text(f"❌ Error: {e}")
            
            del self.user_state[chat_id]
        
        # Admin: Remove subscription
        elif state == 'awaiting_remove_sub' and is_admin and text and text.isdigit():
            target_user = int(text)
            self.subscription_manager.remove_subscription(target_user)
            await message.reply_text(f"✅ Subscription removed for user {target_user}")
            del self.user_state[chat_id]
        
        # Admin: Set channel
        elif state == 'awaiting_set_channel' and is_admin and text:
            self.settings['mandatory_channel'] = text
            self.save_settings()
            await message.reply_text(f"✅ Mandatory channel set to {text}")
            del self.user_state[chat_id]
        
        # Admin: Set price
        elif state == 'awaiting_set_price' and is_admin and text and text.isdigit():
            self.settings['subscription_price'] = int(text)
            self.save_settings()
            await message.reply_text(f"✅ Subscription price set to ₹{text}")
            del self.user_state[chat_id]
        
        # Admin: Set UPI
        elif state == 'awaiting_set_upi' and is_admin and text:
            self.settings['payment_upi'] = text
            self.save_settings()
            await message.reply_text(f"✅ UPI ID set to {text}")
            del self.user_state[chat_id]
        
        # Admin: Add admin
        elif state == 'awaiting_add_admin' and is_admin and text and text.isdigit():
            new_admin = int(text)
            if new_admin not in self.admin_ids:
                self.admin_ids.append(new_admin)
                self.save_admin_config()
                await message.reply_text(f"✅ User {new_admin} added as administrator!")
            else:
                await message.reply_text("⚠️ User is already an administrator!")
            del self.user_state[chat_id]
        
        # Admin: View user
        elif state == 'awaiting_view_user' and is_admin and text and text.isdigit():
            target = int(text)
            if target in self.users:
                uconf = self.users[target]
                status = "🟢 Active" if uconf.is_active else "🔴 Inactive"
                
                if self.subscription_manager.is_subscribed(target):
                    is_trial = self.subscription_manager.is_trial(target)
                    sub_status = "🎁 Trial" if is_trial else "✅ Premium"
                else:
                    sub_status = "❌ Expired"
                
                details = f"""
🔍 <b>User Details - {target}</b>

🎯 <b>Status:</b> {status}
💳 <b>Subscription:</b> {sub_status}
📢 <b>Channels:</b> {len(uconf.channels)}
💰 <b>Base Price:</b> ₹{uconf.base_price}
📈 <b>Total Predictions:</b> {uconf.table_counter}
🚀 <b>Multiplier:</b> {uconf.current_multiplier}x
✅ <b>Wins:</b> {uconf.consecutive_wins}
❌ <b>Losses:</b> {uconf.consecutive_losses}
📋 <b>Current Table Size:</b> {len(uconf.prediction_table)}/{uconf.max_table_rows}
"""
                await message.reply_text(details, parse_mode=ParseMode.HTML)
            else:
                await message.reply_text("❌ User not found in the system!")
            del self.user_state[chat_id]
        
        # NEW: Admin clear user data
        elif state == 'awaiting_clear_user_data' and is_admin and text and text.isdigit():
            target = int(text)
            if target in self.users:
                self.users[target].clear_user_data()
                self.save_user_config(target)
                await message.reply_text(f"✅ All data cleared for user {target}!")
            else:
                await message.reply_text("❌ User not found in the system!")
            del self.user_state[chat_id]
    
    def run(self):
        """Start the bot"""
        application = Application.builder().token(self.token).build()
        
        application.add_handler(CommandHandler(["start", "menu"], self.start))
        application.add_handler(CallbackQueryHandler(self.handle_callback))
        application.add_handler(MessageHandler(filters.ALL, self.handle_message))
        
        logging.info("🚀 Starting PROFESSIONAL WinGo Multi-User Bot...")
        logging.info(f"👑 Administrators: {self.admin_ids}")
        logging.info(f"👥 Total Users: {len(self.users)}")
        logging.info(f"💳 Subscription System: {'Enabled' if self.settings.get('subscription_enabled') else 'Disabled'}")
        logging.info(f"🎁 Trial Period: {self.settings.get('trial_days', 1)} days")
        logging.info("⚡ BOT FEATURES: Different predictions per channel, Fast image generation, Professional messaging")
        
        application.run_polling()

# Main execution
if __name__ == "__main__":
    BOT_TOKEN = "6979013732:AAGDhEYpCdY2cRaobBRJ5NP9m-_pyUlNCI4"
    
    bot = WinGoBotMultiUser(BOT_TOKEN)
    bot.run()
