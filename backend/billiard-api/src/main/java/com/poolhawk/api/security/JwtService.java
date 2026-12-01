package com.poolhawk.api.security;

import io.jsonwebtoken.Claims;
import io.jsonwebtoken.Jwts;
import io.jsonwebtoken.security.Keys;
import jakarta.annotation.PostConstruct;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import javax.crypto.SecretKey;
import java.nio.charset.StandardCharsets;
import java.util.Date;
import java.util.UUID;

@Service
public class JwtService {

    private static final Logger log = LoggerFactory.getLogger(JwtService.class);

    @Value("${jwt.secret:}")
    private String secret;

    @Value("${jwt.expiration:86400000}")
    private long expiration;

    // Token de video: 10 minutos
    private static final long VIDEO_TOKEN_EXPIRATION_MS = 10 * 60 * 1000;

    private SecretKey signingKey;
    private boolean initialized = false;

    @PostConstruct
    public void initialize() {
        if (secret == null || secret.isBlank() || secret.length() < 32) {
            log.error("JWT_SECRET no está configurado o es inseguro (mínimo 32 caracteres). " +
                    "El login fallará hasta que se configure correctamente en .env o application.yml");
            return;
        }
        this.signingKey = Keys.hmacShaKeyFor(secret.getBytes(StandardCharsets.UTF_8));
        this.initialized = true;
        log.info("JWT Service inicializado correctamente");
    }

    private SecretKey getSigningKey() {
        if (!initialized) {
            throw new IllegalStateException("JWT Service no inicializado: JWT_SECRET no configurado");
        }
        return signingKey;
    }

    public String generateToken(String username) {
        if (!initialized) {
            throw new IllegalStateException("JWT Service no inicializado: JWT_SECRET no configurado");
        }
        return Jwts.builder()
                .subject(username)
                .issuedAt(new Date())
                .expiration(new Date(System.currentTimeMillis() + expiration))
                .signWith(getSigningKey())
                .compact();
    }

    /**
     * Genera un token JWT de corta duración (10 min) para acceso a un video específico.
     * Incluye claim 'video_access' con el nombre del archivo (UUID.ext).
     * El agente de visión usa este token como query param: ?token=xxx
     */
    public String generateVideoToken(String filename) {
        if (!initialized) {
            throw new IllegalStateException("JWT Service no inicializado: JWT_SECRET no configurado");
        }
        return Jwts.builder()
                .subject("video-agent")
                .claim("video_access", filename)
                .claim("type", "video_access")
                .issuedAt(new Date())
                .expiration(new Date(System.currentTimeMillis() + VIDEO_TOKEN_EXPIRATION_MS))
                .id(UUID.randomUUID().toString())
                .signWith(getSigningKey())
                .compact();
    }

    /**
     * Genera un token JWT para una partida específica (WebSocket).
     * Incluye claim 'matchId' para aislamiento de sesiones.
     */
    public String generateMatchToken(String matchId, String username) {
        if (!initialized) {
            throw new IllegalStateException("JWT Service no inicializado: JWT_SECRET no configurado");
        }
        return Jwts.builder()
                .subject(username)
                .claim("matchId", matchId)
                .claim("type", "match_access")
                .issuedAt(new Date())
                .expiration(new Date(System.currentTimeMillis() + expiration))
                .id(UUID.randomUUID().toString())
                .signWith(getSigningKey())
                .compact();
    }

    public boolean validateToken(String token) {
        if (!initialized) {
            return false;
        }
        try {
            Jwts.parser().verifyWith(getSigningKey()).build().parseSignedClaims(token);
            return true;
        } catch (Exception e) {
            return false;
        }
    }

    /**
     * Valida un token de acceso a video y verifica que coincida con el filename esperado.
     */
    public boolean validateVideoToken(String token, String expectedFilename) {
        if (!initialized) {
            return false;
        }
        try {
            Claims claims = Jwts.parser().verifyWith(getSigningKey()).build().parseSignedClaims(token).getPayload();
            String type = claims.get("type", String.class);
            String filename = claims.get("video_access", String.class);
            return "video_access".equals(type) && expectedFilename.equals(filename);
        } catch (Exception e) {
            return false;
        }
    }

    public String extractUsername(String token) {
        if (!initialized) {
            throw new IllegalStateException("JWT Service no inicializado: JWT_SECRET no configurado");
        }
        Claims claims = Jwts.parser().verifyWith(getSigningKey()).build().parseSignedClaims(token).getPayload();
        return claims.getSubject();
    }

    /**
     * Obtiene el username desde el token (alias para compatibilidad).
     */
    public String getUsernameFromToken(String token) {
        return extractUsername(token);
    }

    /**
     * Extrae el matchId del token si está presente como claim personalizado.
     * Retorna null si no está presente.
     */
    public String getMatchIdFromToken(String token) {
        if (!initialized) {
            throw new IllegalStateException("JWT Service no inicializado: JWT_SECRET no configurado");
        }
        Claims claims = Jwts.parser().verifyWith(getSigningKey()).build().parseSignedClaims(token).getPayload();
        return claims.get("matchId", String.class);
    }
}