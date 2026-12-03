"""Response protection shared by the SPA, authentication failures and MCP."""
from app.core.config import settings


class SecurityHeadersMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)

        async def secured(message):
            if message['type'] == 'http.response.start':
                headers = list(message.get('headers', []))
                content_type = dict(headers).get(b'content-type', b'').split(b';')[0]
                # The authenticated PDF preview is intentionally embedded by our
                # own artifact panel. All other pages reject framing entirely.
                pdf_preview = (content_type == b'application/pdf' and
                    scope.get('path', '').startswith('/api/artifacts/') and
                    '/download/' in scope.get('path', ''))
                values = {
                    'x-content-type-options': 'nosniff',
                    'x-frame-options': 'SAMEORIGIN' if pdf_preview else 'DENY',
                    'referrer-policy': 'strict-origin-when-cross-origin',
                    'permissions-policy': 'camera=(), microphone=(), geolocation=()',
                    # GIS and Drive authorization use popups.
                    'cross-origin-opener-policy': 'same-origin-allow-popups',
                    'content-security-policy': (
                        "default-src 'self'; base-uri 'self'; object-src 'none'; "
                        + ("frame-ancestors 'self'; " if pdf_preview else "frame-ancestors 'none'; ") + "form-action 'self'; "
                        "script-src 'self' https://accounts.google.com/gsi/; "
                        "style-src 'self' 'unsafe-inline' https://accounts.google.com/gsi/ https://fonts.googleapis.com; "
                        "font-src 'self' data: https://fonts.gstatic.com; img-src 'self' data: blob:; "
                        "frame-src 'self' blob: https://accounts.google.com/gsi/; "
                        "connect-src 'self' https://accounts.google.com/gsi/ https://www.googleapis.com"
                        + (" ws: http://localhost:*" if settings.ENVIRONMENT == 'development' else '')
                    ),
                }
                if settings.ENVIRONMENT == 'production':
                    values['strict-transport-security'] = 'max-age=31536000'
                if scope.get('path', '').startswith(('/api/', '/mcp')):
                    values['cache-control'] = 'private, no-store'
                headers = [(k, v) for k, v in headers if k.decode().lower() not in values]
                headers.extend((k.encode(), v.encode()) for k, v in values.items())
                message = {**message, 'headers': headers}
            await send(message)

        await self.app(scope, receive, secured)
