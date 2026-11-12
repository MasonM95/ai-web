"""
YouTube scraping tools for MCP (Model Context Protocol).

This module provides tools for searching YouTube videos, getting video details,
fetching transcripts, and more using the ytscrape library.
"""

from __future__ import annotations

import os
import asyncio
from typing import AsyncIterator, Iterator, List, Optional, Union

# Workaround for FastMCP log_level validation issue
# Set FASTMCP_LOG_LEVEL explicitly to avoid trailing space issues
os.environ['FASTMCP_LOG_LEVEL'] = 'INFO'

from fastmcp import FastMCP

# Initialize the FastMCP server for YouTube tools
yt_mcp = FastMCP(name="YouTubeScraper")


@yt_mcp.tool
def search_videos(
    query: str,
    max_results: int = 10,
    filter: Optional[str] = None,
    language: Optional[str] = None,
    region: Optional[str] = None,
) -> List[dict]:
    """
    Search YouTube for videos matching the query.
    
    Args:
        query: Search query string
        max_results: Maximum number of results to return (default: 10)
        filter: Filter to apply (e.g., 'videos', 'channels', 'playlists')
        language: Language code for results (e.g., 'en')
        region: Region code for results (e.g., 'US')
    
    Returns:
        List of video dictionaries with title, url, channel, duration, views, etc.
    """
    from ytscrape import YouTube, SearchFilter 
    # Prepare YouTube constructor arguments
    yt_args = {}
    if language is not None:
        yt_args['language'] = language
    if region is not None:
        yt_args['region'] = region
    
    with YouTube(**yt_args) as yt:
        # Convert string filter to SearchFilter enum if provided
        search_filter = None
        if filter:
            try:
                search_filter = SearchFilter[filter.upper()]
            except KeyError:
                # If the filter name doesn't match enum, ignore it
                pass
        
        # Perform search
        search_kwargs = {
            'query': query,
            'max_results': max_results,
        }
        if search_filter is not None:
            search_kwargs['filter'] = search_filter
        results = yt.search(**search_kwargs)
        
        # Convert results to list of dictionaries
        videos = []
        for video in results:
            videos.append({
                "title": video.title,
                "url": video.url,
                "channel": video.channel,
                "duration": video.duration,
                "views": video.views,
                "views_text": video.views_text,
                "published_text": video.published_text,
                "description": getattr(video, 'description', None),
                "thumbnail": getattr(video, 'thumbnail', None),
            })
        
        return videos


@yt_mcp.tool
def get_video_details(video_id_or_url: str, language: Optional[str] = None, region: Optional[str] = None) -> dict:
    """
    Get detailed information for a specific YouTube video.
    
    Args:
        video_id_or_url: YouTube video ID or full URL
        language: Language code for interface (e.g., 'en')
        region: Region code for content (e.g., 'US')
    
    Returns:
        Dictionary containing video details like title, channel, views, length, etc.
    """
    from ytscrape import YouTube 
    # Prepare YouTube constructor arguments
    yt_args = {}
    if language is not None:
        yt_args['language'] = language
    if region is not None:
        yt_args['region'] = region
    
    with YouTube(**yt_args) as yt:
        video = yt.video(video_id_or_url)
        
        return {
            "title": video.title,
            "url": video.url,
            "channel": video.channel,
            "channel_url": getattr(video, 'channel_url', None),
            "views": video.views,
            "length_seconds": video.length_seconds,
            "published_at": video.published_at.isoformat() if video.published_at else None,
            "category": video.category,
            "is_live": video.is_live,
            "keywords": list(video.keywords) if video.keywords else [],
            "description": getattr(video, 'description', None),
            "thumbnail": getattr(video, 'thumbnail', None),
        }


@yt_mcp.tool
def get_video_transcript(video_id_or_url: str, languages: Optional[List[str]] = ['en'], language: Optional[str] = None, region: Optional[str] = None, plain_text: bool = False) -> Union[List[dict], str]:
    """
    Get the transcript for a YouTube video.
    
    Args:
        video_id_or_url: YouTube video ID or full URL
        languages: List of language codes to try (e.g., ['en', 'es']). 
                  If None, tries to get ['en'] transcript.
        language: Language code for interface (e.g., 'en')
        region: Region code for content (e.g., 'US')
        plain_text: If True, returns a single string with the transcript text 
                   (timestamps omitted). If False, returns list of dicts with
                   'text', 'start', 'duration'.
    
    Returns:
        If plain_text=False: List of transcript entries with 'text', 'start', and 'duration' fields.
        If plain_text=True: A single string containing the full transcript text.
    """
    from ytscrape import YouTube 
    # Prepare YouTube constructor arguments
    yt_args = {}
    if language is not None:
        yt_args['language'] = language
    if region is not None:
        yt_args['region'] = region
    
    with YouTube(**yt_args) as yt:
        transcript = yt.transcript(video_id_or_url, languages=languages)
        
        if plain_text:
            # Concatenate all text snippets into a single string
            return " ".join(snippet.text for snippet in transcript)
        else:
            return [
                {
                    "text": snippet.text,
                    "start": snippet.start,
                    "duration": snippet.duration,
                }
                for snippet in transcript
            ]


# @yt_mcp.tool
# def get_video_transcript_text(video_id_or_url: str, languages: Optional[List[str]] = None, language: Optional[str] = None, region: Optional[str] = None) -> str:
#     """
#     Get the transcript for a YouTube video as a single plain text block (without timestamps).
    
#     Args:
#         video_id_or_url: YouTube video ID or full URL
#         languages: List of language codes to try (e.g., ['en', 'es']). 
#                   If None, tries to get any available transcript.
#         language: Language code for interface (e.g., 'en')
#         region: Region code for content (e.g., 'US')
    
#     Returns:
#         A single string containing the full transcript text.
#     """
#     from ytscrape import YouTube

#     yt_args = {}
#     if language is not None:
#         yt_args['language'] = language
#     if region is not None:
#         yt_args['region'] = region
    
#     with YouTube(**yt_args) as yt:
#         transcript = yt.transcript(video_id_or_url, languages=languages)
#         # Concatenate all text snippets into a single string
#         return " ".join(snippet.text for snippet in transcript)



@yt_mcp.tool
def get_channel_details(channel_id_or_url: str) -> dict:
    """
    Get detailed information for a YouTube channel.
    
    Args:
        channel_id_or_url: YouTube channel ID or full URL
    
    Returns:
        Dictionary containing channel details like name, description, subscriber count, etc.
    """
    from ytscrape import YouTube

    with YouTube() as yt:
        channel = yt.channel(channel_id_or_url)
        
        subscriber_count = getattr(channel, 'subscriber_count', None)
        video_count = getattr(channel, 'video_count', None)
        view_count = getattr(channel, 'view_count', None)
        joined_date = getattr(channel, 'joined_date', None)
        if joined_date is not None:
            try:
                joined_date = joined_date.isoformat()
            except AttributeError:
                pass  # already a string
        country = getattr(channel, 'country', None)
        keywords = list(channel.keywords) if channel.keywords else []
        
        return {
            "title": channel.title,
            "url": channel.url,
            "description": channel.description,
            "subscriber_count": subscriber_count,
            "video_count": video_count,
            "view_count": view_count,
            "joined_date": joined_date,
            "country": country,
            "keywords": keywords,
        }


@yt_mcp.tool
def search_channels(
    query: str,
    max_results: int = 10,
    language: Optional[str] = None,
    region: Optional[str] = None,
) -> List[dict]:
    """
    Search YouTube for channels matching the query.
    
    Args:
        query: Search query string
        max_results: Maximum number of results to return (default: 10)
        language: Language code for results (e.g., 'en')
        region: Region code for results (e.g., 'US')
    
    Returns:
        List of channel dictionaries with title, url, subscriber count, etc.
    """
    from ytscrape import YouTube, SearchFilter

    # Prepare YouTube constructor arguments
    yt_args = {}
    if language is not None:
        yt_args['language'] = language
    if region is not None:
        yt_args['region'] = region
    
    with YouTube(**yt_args) as yt:
        results = yt.search(
            query,
            filter=SearchFilter.CHANNELS,
            max_results=max_results,
        )
        
        channels = []
        for channel in results:
            channels.append({
                "title": channel.title,
                "url": channel.url,
                "subscriber_count": getattr(channel, 'subscriber_count', None),
                "video_count": getattr(channel, 'video_count', None),
                "description": getattr(channel, 'description', None),
            })
        
        return channels


@yt_mcp.tool
async def search_videos_async(
    query: str,
    max_results: int = 10,
    filter: Optional[str] = None,
    language: Optional[str] = None,
    region: Optional[str] = None,
) -> List[dict]:
    """
    Asynchronously search YouTube for videos matching the query.
    
    Args:
        query: Search query string
        max_results: Maximum number of results to return (default: 10)
        filter: Filter to apply (e.g., 'videos', 'channels', 'playlists')
        language: Language code for results (e.g., 'en')
        region: Region code for results (e.g., 'US')
    
    Returns:
        List of video dictionaries with title, url, channel, duration, views, etc.
    """
    # Prepare AsyncYouTube constructor arguments
    yt_args = {}
    if language is not None:
        yt_args['language'] = language
    if region is not None:
        yt_args['region'] = region
    
    from ytscrape import AsyncYouTube, SearchFilter
    
    async with AsyncYouTube(**yt_args) as yt:
        # Convert string filter to SearchFilter enum if provided
        search_filter = None
        if filter:
            try:
                search_filter = SearchFilter[filter.upper()]
            except KeyError:
                # If the filter name doesn't match enum, ignore it
                pass
        
        # Perform search
        search_kwargs = {
            'query': query,
            'max_results': max_results,
        }
        if search_filter is not None:
            search_kwargs['filter'] = search_filter
        results = await yt.search(**search_kwargs)
        
        # Convert results to list of dictionaries
        videos = []
        async for video in results:
            videos.append({
                "title": video.title,
                "url": video.url,
                "channel": video.channel,
                "duration": video.duration,
                "views": video.views,
                "views_text": video.views_text,
                "published_text": video.published_text,
                "description": getattr(video, 'description', None),
                "thumbnail": getattr(video, 'thumbnail', None),
            })
        
        return videos


@yt_mcp.tool
async def get_video_details_async(video_id_or_url: str, language: Optional[str] = None, region: Optional[str] = None) -> dict:
    """
    Asynchronously get detailed information for a specific YouTube video.
    
    Args:
        video_id_or_url: YouTube video ID or full URL
        language: Language code for interface (e.g., 'en')
        region: Region code for content (e.g., 'US')
    
    Returns:
        Dictionary containing video details like title, channel, views, length, etc.
    """
    # Prepare AsyncYouTube constructor arguments
    yt_args = {}
    if language is not None:
        yt_args['language'] = language
    if region is not None:
        yt_args['region'] = region
    
    from ytscrape import AsyncYouTube
    
    async with AsyncYouTube(**yt_args) as yt:
        video = await yt.video(video_id_or_url)
        
        return {
            "title": video.title,
            "url": video.url,
            "channel": video.channel,
            "channel_url": getattr(video, 'channel_url', None),
            "views": video.views,
            "length_seconds": video.length_seconds,
            "published_at": video.published_at.isoformat() if video.published_at else None,
            "category": video.category,
            "is_live": video.is_live,
            "keywords": list(video.keywords) if video.keywords else [],
            "description": getattr(video, 'description', None),
            "thumbnail": getattr(video, 'thumbnail', None),
        }


# Optional: Add a resource for trending videos
@yt_mcp.resource("youtube://trending/{region}")
def get_trending_videos(region: str, max_results: int = 10) -> List[dict]:
    """
    Get trending YouTube videos for a specific region.
    
    Args:
        region: Region code (e.g., 'US', 'GB', 'JP')
        max_results: Maximum number of results to return (default: 10)
    
    Returns:
        List of trending video dictionaries.
    """
    from ytscrape import YouTube
    with YouTube() as yt:
        results = yt.trending(region=region, max_results=max_results)
        
        videos = []
        for video in results:
            videos.append({
                "title": video.title,
                "url": video.url,
                "channel": video.channel,
                "duration": video.duration,
                "views": video.views,
                "views_text": video.views_text,
                "published_text": video.published_text,
            })
        
        return videos


if __name__ == "__main__":
    # This allows running the module directly for testing
    yt_mcp.run()