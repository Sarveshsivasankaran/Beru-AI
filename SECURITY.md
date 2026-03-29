# Security Implementation Guide for BERU AI

## Overview
This document details all security hardening measures implemented in the BERU AI project to protect against common web attacks and vulnerabilities.

---

## 🛡️ Security Features Implemented

### 1. **CORS Protection**
- **Issue**: Unrestricted CORS allows any domain to make requests
- **Solution**: 
  - CORS restricted to whitelisted origins via `ALLOWED_ORIGINS` config
  - Methods restricted to: GET, POST, PUT, DELETE
  - Headers restricted to: Content-Type, Authorization
  - Preflight requests cached for 1 hour

```env
# .env
ALLOWED_ORIGINS=http://localhost:8000,http://127.0.0.1:8000,https://yourdomain.com
```

---

### 2. **HTTP Security Headers**
- **Features Implemented**:
  - **Content-Security-Policy (CSP)**: Prevents inline scripts and restricts resource loading
  - **X-Frame-Options**: DENY - prevents clickjacking attacks
  - **X-Content-Type-Options**: nosniff - prevents MIME type sniffing
  - **X-XSS-Protection**: 1; mode=block - enables XSS browser filter
  - **Strict-Transport-Security (HSTS)**: Forces HTTPS (configurable)
  - **Permissions-Policy**: Disables geolocation, microphone, camera access
  - **Referrer-Policy**: no-referrer-when-downgrade

---

### 3. **Rate Limiting**
- **Implementation**: slowapi library
- **Default**: 100 requests per 60 seconds per IP
- **Configuration**:
```env
RATE_LIMIT_ENABLED=true
RATE_LIMIT_REQUESTS=100
RATE_LIMIT_PERIOD=60
```
- **Protection Against**: Brute force attacks, DoS attacks, credential stuffing

---

### 4. **Session Security**
- **Secure Flags**:
  - `httponly=true` - Prevents JavaScript from accessing session cookies
  - `samesite=strict` - Prevents CSRF attacks
  - `secure=false` (set to true for HTTPS only)
  - `max_age=86400` - 24-hour session expiration
- **Configuration**:
```env
SESSION_SECURE=false  # Set to true for HTTPS
SESSION_HTTPONLY=true
SESSION_SAMESITE=strict
SESSION_MAX_AGE=86400
```

---

### 5. **Input Validation & Sanitization**
- **Pydantic Validators**: All API requests validated
  - Message: 1-50,000 characters
  - Session ID: Alphanumeric + hyphens/underscores only
  - Token length: Max 10,000 characters
  - Model name: Alphanumeric + dots/hyphens/colons only, max 100 chars

- **Output Sanitization**:
  - HTML escape all user-generated content
  - Base64 image validation
  - URL validation for profile pictures

---

### 6. **Authentication Security**
- **Google OAuth Integration**:
  - Clock skew tolerance: 600 seconds (10 minutes)
  - Email verification required
  - Token expiration checks
  - Invalid token structure detection

- **Logging**:
```env
LOG_FAILED_AUTH=true  # Log all failed authentication attempts
LOG_SECURITY_EVENTS=true  # Log all security-related events
```

---

### 7. **Authorization & Access Control**
- **Session Ownership Verification**:
  - All session endpoints verify user owns the session
  - Prevents unauthorized access to other users' data
  - Returns 403 Forbidden if access denied
  - Logs unauthorized access attempts

- **Protected Endpoints**:
  - `/api/chat` - Requires user authentication
  - `/api/history/{session_id}` - Requires ownership verification
  - `/api/sessions` - Requires authentication
  - `/api/sessions/{session_id}` - Requires ownership verification

---

### 8. **Database Security**
- **Connection Settings**:
  - Timeout: `Config.DATABASE_TIMEOUT` (30 seconds default)
  - WAL (Write-Ahead Logging) enabled for better concurrency
  - Synchronous mode: FULL for data integrity
  - Parameterized queries prevent SQL injection

- **Configuration**:
```env
DATABASE_TIMEOUT=30
DATABASE_ENCRYPTION_ENABLED=false  # Enable for sensitive data
```

---

### 9. **Secret Key Management**
- **Current Implementation**:
  - Generates secure random key on first run if not provided
  - Requires 32+ character key
  - **IMPORTANT**: Set SECRET_KEY environment variable in production

```env
# Generate secure key:
# python -c "import secrets; print(secrets.token_urlsafe(32))"
SECRET_KEY=<your-secure-key-here>
```

---

### 10. **API Configuration Hardening**
- **Disabled in Production**:
  - Swagger UI (`docs_url=None`)
  - ReDoc (`redoc_url=None`)
  - OpenAPI schema (`openapi_url=None`)
- **Config Endpoint**: Only returns Google Client ID if configured
- **Server Host**: Changed from `0.0.0.0` to `127.0.0.1` by default

```env
HOST=127.0.0.1  # Don't expose to all interfaces by default
PORT=8000
```

---

### 11. **Request Size Limits**
- **Default Limit**: 5MB
- **Configuration**:
```env
MAX_REQUEST_SIZE=5242880  # 5MB in bytes
REQUEST_TIMEOUT=30  # seconds
```

---

### 12. **Error Handling**
- **Security Best Practices**:
  - Generic error messages (no stack traces to clients)
  - 500 errors return safe messages
  - Validation errors return 400 with safe details
  - Unauthorized access returns 401
  - Forbidden access returns 403

---

### 13. **Security Logging**
- **Events Logged**:
  - Failed authentication attempts
  - Unauthorized access attempts
  - Invalid model names
  - Rate limit violations
  - Security token errors

- **Usage**:
```python
if Config.LOG_SECURITY_EVENTS:
    security_logger.warning(f"Event details: {...}")
```

---

## 🔧 Configuration for Different Environments

### Local Development
```env
HOST=127.0.0.1
PORT=8000
SESSION_SECURE=false
ENABLE_HSTS=false
ALLOWED_ORIGINS=http://localhost:8000,http://127.0.0.1:8000
RATE_LIMIT_ENABLED=true
```

### Production (HTTPS)
```env
HOST=0.0.0.0  # Use reverse proxy (Nginx) in front
PORT=8000
SESSION_SECURE=true
SESSION_HTTPONLY=true
ENABLE_HSTS=true
HSTS_MAX_AGE=31536000
ALLOWED_ORIGINS=https://yourdomain.com
RATE_LIMIT_ENABLED=true
RATE_LIMIT_REQUESTS=50
RATE_LIMIT_PERIOD=60
LOG_SECURITY_EVENTS=true
LOG_FAILED_AUTH=true
SECRET_KEY=<long-random-key>
GOOGLE_CLIENT_ID=<your-client-id>
```

---

## 🚀 Security Checklist for Deployment

- [ ] Set `SECRET_KEY` to a strong random value
- [ ] Configure `GOOGLE_CLIENT_ID`
- [ ] Set `SESSION_SECURE=true` (requires HTTPS)
- [ ] Set `ENABLE_HSTS=true` (requires HTTPS)
- [ ] Configure `ALLOWED_ORIGINS` to your domain
- [ ] Use HTTPS with valid SSL certificate
- [ ] Deploy behind reverse proxy (Nginx/HAProxy)
- [ ] Enable security logging
- [ ] Set up log monitoring and alerts
- [ ] Regular security updates for dependencies
- [ ] Database backups enabled
- [ ] Rate limiting adjusted for your traffic patterns

---

## 📦 Dependencies for Security

The following packages were added for security:

```
slowapi>=0.1.9             # Rate limiting
cryptography>=43.0.0       # Encryption
python-jose>=3.3.0         # JWT support
passlib>=1.7.4             # Password hashing
bcrypt>=4.0.0              # Secure password hashing
secure>=0.3.0              # HTTP headers security
```

---

## 🐛 Known Risks & Mitigations

| Risk | Mitigation |
|------|-----------|
| Database file exposure | Use file permissions, keep outside web root |
| Token replay attacks | Session timeout, secure cookies |
| XSS attacks | Input sanitization, CSP headers, HTML escape |
| CSRF attacks | CSRF tokens (session middleware), SameSite cookie |
| Brute force | Rate limiting + account lockout (future) |
| Unsecured API docs | Disabled in production |
| Default secrets | Enforced via config validation |

---

## 🔍 Security Testing Recommendations

### Test Rate Limiting
```bash
for i in {1..101}; do curl http://localhost:8000/api/config; done
# Should see 429 Too Many Requests after limit
```

### Test CORS
```bash
curl -H "Origin: http://evil.com" \
     -H "Access-Control-Request-Method: POST" \
     http://localhost:8000/api/chat
# Should be blocked
```

### Test CSP Headers
```bash
curl -I http://localhost:8000/
# Verify Content-Security-Policy header present
```

### Test Authorization
```bash
# Without session
curl http://localhost:8000/api/chat

# With another user's session
curl -b "session=other_user_token" http://localhost:8000/api/sessions
```

---

## 📚 Additional Resources

- [OWASP Top 10](https://owasp.org/www-project-top-ten/)
- [FastAPI Security](https://fastapi.tiangolo.com/tutorial/security/)
- [HTTP Headers Security](https://securityheaders.com/)
- [CSP Guide](https://developer.mozilla.org/en-US/docs/Web/HTTP/CSP)

---

## 🚨 Reporting Security Issues

If you discover a security vulnerability, please email security@example.com instead of using the issue tracker.

---

**Last Updated**: March 29, 2026
**Version**: 1.0
