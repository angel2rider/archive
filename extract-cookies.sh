#!/bin/bash

# Netflix Cookie Extractor for macOS
# Extracts cookies from Chrome or Safari for Netflix authentication

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
COOKIE_FILE="$SCRIPT_DIR/netflix-cookies.txt"

echo "🎬 Netflix Cookie Extractor"
echo "=========================="
echo ""
echo "This script will help you export Netflix cookies from your browser."
echo "Cookies are safer than passwords and expire automatically."
echo ""

# Check if Chrome or Safari is available
if [[ "$1" == "--chrome" ]] || [[ "$1" == "-c" ]]; then
    BROWSER="chrome"
elif [[ "$1" == "--safari" ]] || [[ "$1" == "-s" ]]; then
    BROWSER="safari"
else
    echo "Which browser do you use for Netflix?"
    echo "1) Google Chrome"
    echo "2) Safari"
    echo ""
    read -p "Enter choice (1-2): " choice
    
    case $choice in
        1) BROWSER="chrome" ;;
        2) BROWSER="safari" ;;
        *) echo "Invalid choice, defaulting to Chrome"; BROWSER="chrome" ;;
    esac
fi

echo ""
echo "Selected browser: $BROWSER"
echo ""

case $BROWSER in
    chrome)
        echo "📋 Chrome Cookie Extraction Instructions:"
        echo ""
        echo "Option A: Using Chrome Extension (Recommended)"
        echo "1. Install 'Get cookies.txt LOCALLY' extension from Chrome Web Store"
        echo "2. Go to https://www.netflix.com and log in"
        echo "3. Click the extension icon → 'Export cookies.txt'"
        echo "4. Save the file to: $COOKIE_FILE"
        echo ""
        echo "Option B: Using Chrome DevTools"
        echo "1. Go to https://www.netflix.com and log in"
        echo "2. Press F12 → Application tab → Cookies → https://www.netflix.com"
        echo "3. Right-click on cookies list → 'Export cookies as JSON'"
        echo "4. Convert to Netscape format using: ./convert-cookies.sh <your-file.json>"
        echo ""
        read -p "Press Enter when you've saved the cookies file..."
        ;;
        
    safari)
        echo "📋 Safari Cookie Extraction Instructions:"
        echo ""
        echo "1. Go to https://www.netflix.com and log in"
        echo "2. In Safari menu: Develop → Show Web Inspector"
        echo "3. Go to 'Storage' tab → Cookies → https://www.netflix.com"
        echo "4. Right-click and export all cookies"
        echo "5. Save to: $COOKIE_FILE"
        echo ""
        echo "Alternatively, use this command to extract Safari cookies:"
        echo "  defaults read com.apple.Safari Cookies"
        echo ""
        read -p "Press Enter when you've saved the cookies file..."
        ;;
esac

# Verify cookie file exists
if [[ -f "$COOKIE_FILE" ]]; then
    echo ""
    echo "✅ Cookie file found at: $COOKIE_FILE"
    echo ""
    echo "Testing cookie validity..."

    # Simple test to check if file has content
    if [[ -s "$COOKIE_FILE" ]]; then
        # A real logged-in Netflix session must contain these cookies
        if grep -q "NetflixId" "$COOKIE_FILE" && grep -q "SecureNetflixId" "$COOKIE_FILE"; then
            echo "✅ Cookies appear valid!"
            echo ""
            echo "You can now use the download script:"
            echo "  ./download-netflix.sh <netflix-url>"
        else
            echo "⚠️  Cookie file does not contain NetflixId / SecureNetflixId."
            echo "   It is not a logged-in Netflix session. Log in on netflix.com"
            echo "   and export again, or skip this step entirely with:"
            echo "     ./download-netflix.sh <netflix-url> --browser chrome"
            exit 1
        fi
    else
        echo "⚠️  Cookie file is empty. Please try again."
        exit 1
    fi
else
    echo ""
    echo "⚠️  Cookie file not found at: $COOKIE_FILE"
    echo "Please save your cookies to this location and run this script again,"
    echo "or skip the cookie file and let yt-dlp read the browser itself:"
    echo "  ./download-netflix.sh <netflix-url> --browser chrome"
    exit 1
fi
