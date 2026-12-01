package com.poolhawk.api.websocket;

import com.poolhawk.api.security.JwtService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.server.ServerHttpRequest;
import org.springframework.http.server.ServerHttpResponse;
import org.springframework.stereotype.Component;
import org.springframework.web.socket.WebSocketHandler;
import org.springframework.web.socket.server.HandshakeInterceptor;

import java.util.List;
import java.util.Map;

/**
 * Interceptor para autenticar conexiones WebSocket con JWT.
 * 
 * Requiere:
 * - Token JWT válido (query param ?token=... o header Authorization: Bearer)
 * - El token DEBE contener claim 'matchId' (generado por JwtService.generateMatchToken)
 * - Opcional: query param 'matchId' que debe coincidir con el del token (defensa en profundidad)
 * 
 * Esto garantiza aislamiento: cada sesión WS solo recibe eventos de su partida.
 */
@Component
public class JwtHandshakeInterceptor implements HandshakeInterceptor {

    private static final Logger log = LoggerFactory.getLogger(JwtHandshakeInterceptor.class);

    private final JwtService jwtService;

    public JwtHandshakeInterceptor(JwtService jwtService) {
        this.jwtService = jwtService;
    }

    @Override
    public boolean beforeHandshake(ServerHttpRequest request, ServerHttpResponse response,
                                   WebSocketHandler wsHandler, Map<String, Object> attributes) {
        String token = null;
        String queryMatchId = null;

        // 1. Parsear query parameters para token y matchId explícito
        String query = request.getURI().getQuery();
        if (query != null) {
            for (String param : query.split("&")) {
                String[] kv = param.split("=");
                if (kv.length == 2) {
                    if ("token".equals(kv[0])) {
                        token = kv[1];
                    } else if ("matchId".equals(kv[0])) {
                        queryMatchId = kv[1];
                    }
                }
            }
        }

        // 2. Si no hay token en query, intentar header Authorization: Bearer xxx
        if (token == null) {
            List<String> authHeader = request.getHeaders().get("Authorization");
            if (authHeader != null && !authHeader.isEmpty()) {
                String header = authHeader.get(0);
                if (header.startsWith("Bearer ")) {
                    token = header.substring(7);
                }
            }
        }

        // 3. Validar token
        if (token == null || token.isBlank()) {
            log.warn("WebSocket handshake RECHAZADO - Token nulo o vacío");
            response.setStatusCode(org.springframework.http.HttpStatus.UNAUTHORIZED);
            return false;
        }

        try {
            if (!jwtService.validateToken(token)) {
                log.warn("WebSocket handshake RECHAZADO - Token JWT inválido o expirado");
                response.setStatusCode(org.springframework.http.HttpStatus.UNAUTHORIZED);
                return false;
            }

            String username = jwtService.getUsernameFromToken(token);
            String tokenMatchId = jwtService.getMatchIdFromToken(token);

            // 4. El token DEBE tener matchId (tipo match_access)
            if (tokenMatchId == null || tokenMatchId.isBlank()) {
                log.warn("WebSocket handshake RECHAZADO - Token sin claim 'matchId' (use generateMatchToken)");
                response.setStatusCode(org.springframework.http.HttpStatus.FORBIDDEN);
                return false;
            }

            // 5. Si se pasó matchId en query, debe coincidir con el del token (defensa en profundidad)
            if (queryMatchId != null && !queryMatchId.equals(tokenMatchId)) {
                log.warn("WebSocket handshake RECHAZADO - matchId en query ({}) no coincide con token ({})", 
                        queryMatchId, tokenMatchId);
                response.setStatusCode(org.springframework.http.HttpStatus.FORBIDDEN);
                return false;
            }

            // 6. Todo OK: registrar atributos para el handler
            attributes.put("jwt_token", token);
            attributes.put("username", username);
            attributes.put("matchId", tokenMatchId);
            
            log.info("WebSocket handshake OK - user: {}, matchId: {}", username, tokenMatchId);
            return true;

        } catch (Exception e) {
            log.warn("WebSocket handshake RECHAZADO - Error validando token: {}", e.getMessage());
            response.setStatusCode(org.springframework.http.HttpStatus.UNAUTHORIZED);
            return false;
        }
    }

    @Override
    public void afterHandshake(ServerHttpRequest request, ServerHttpResponse response,
                               WebSocketHandler wsHandler, Exception exception) {
        // No necesitamos lógica post-handshake
    }
}