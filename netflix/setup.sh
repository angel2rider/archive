#!/bin/bash

# Quick setup script for Netflix Downloader

echo "🎬 Netflix 4K Downloader - Quick Setup"
echo "======================================="
echo ""

# Check for Homebrew
if ! command -v brew &> /dev/null; then
    echo "📦 Installing Homebrew..."
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
else
    echo "✓ Homebrew already installed"
fi

echo ""
echo "📦 Installing dependencies..."

# Install yt-dlp
if command -v yt-dlp &> /dev/null; then
    echo "✓ yt-dlp already installed"
    yt-dlp --version
else
    echo "  → Installing yt-dlp..."
    brew install yt-dlp
fi

# Install ffmpeg
if command -v ffmpeg &> /dev/null; then
    echo "✓ ffmpeg already installed"
    ffmpeg -version | head -1
else
    echo "  → Installing ffmpeg..."
    brew install ffmpeg
fi

echo ""
echo "🔧 Making scripts executable..."
chmod +x extract-cookies.sh
chmod +x download-netflix.sh

echo ""
echo "✅ Setup complete!"
echo ""
echo "Next steps:"
echo "1. Run: ./extract-cookies.sh"
echo "   (This will guide you to export Netflix cookies from your browser)"
echo ""
echo "2. Run: ./download-netflix.sh <netflix-url>"
echo "   Example: ./download-netflix.sh 'https://www.netflix.com/title/81234567'"
echo ""
echo "For 4K downloads, use:"
echo "  ./download-netflix.sh -q 2160 <netflix-url>"
echo ""
