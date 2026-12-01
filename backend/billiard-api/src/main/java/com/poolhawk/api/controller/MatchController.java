package com.poolhawk.api.controller;

import com.poolhawk.api.dto.CrearPartidaRapidaRequest;
import com.poolhawk.api.dto.CrearPartidaRequest;
import com.poolhawk.api.dto.MatchTokenResponse;
import com.poolhawk.api.dto.PartidaResponse;
import com.poolhawk.api.mapper.PartidaMapper;
import com.poolhawk.api.security.JwtService;
import com.poolhawk.api.service.MatchService;
import com.poolhawk.domain.match.Partida;
import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.List;

/**
 * Controlador REST para la gestión de partidas.
 * Expone endpoints para crear, consultar y listar partidas.
 */
@RestController
@RequestMapping("/api/v1/matches")
public class MatchController {

    private final MatchService matchService;
    private final PartidaMapper mapper;
    private final JwtService jwtService;

    public MatchController(MatchService matchService, PartidaMapper mapper, JwtService jwtService) {
        this.matchService = matchService;
        this.mapper = mapper;
        this.jwtService = jwtService;
    }

    /**
     * Crea una nueva partida.
     * 
     * @param request datos de creación validados
     * @return la partida creada con HTTP 201
     */
    @PostMapping
    public ResponseEntity<PartidaResponse> crear(@Valid @RequestBody CrearPartidaRequest request) {
        Partida partida = matchService.crear(request);
        return ResponseEntity.status(HttpStatus.CREATED).body(mapper.toResponse(partida));
    }

    /**
     * Crea una partida rápida (Por Puntos, 1vs1) para análisis de video.
     * 
     * @param request nombres de los 2 jugadores
     * @return la partida creada con HTTP 201
     */
    @PostMapping("/quick")
    public ResponseEntity<PartidaResponse> crearRapida(@Valid @RequestBody CrearPartidaRapidaRequest request) {
        Partida partida = matchService.crearRapidaParaVideo(request.jugador1(), request.jugador2());
        return ResponseEntity.status(HttpStatus.CREATED).body(mapper.toResponse(partida));
    }

    /**
     * Consulta una partida por su id.
     * 
     * @param id identificador de la partida
     * @return la partida con HTTP 200
     */
    @GetMapping("/{id}")
    public ResponseEntity<PartidaResponse> obtener(@PathVariable String id) {
        Partida partida = matchService.buscar(id);
        return ResponseEntity.ok(mapper.toResponse(partida));
    }

    /**
     * Lista todas las partidas almacenadas.
     * 
     * @return lista de partidas con HTTP 200
     */
    @GetMapping
    public ResponseEntity<List<PartidaResponse>> listar() {
        List<PartidaResponse> partidas = matchService.listarTodas()
            .stream().map(mapper::toResponse).toList();
        return ResponseEntity.ok(partidas);
    }

    /**
     * Genera un token JWT para conexión WebSocket a una partida específica.
     * El frontend debe llamar a esto después de crear/obtener una partida y antes de conectar WS.
     * 
     * @param id identificador de la partida
     * @return token JWT con claim 'matchId' + expiración
     */
    @GetMapping("/{id}/ws-token")
    public ResponseEntity<MatchTokenResponse> getWsToken(@PathVariable String id) {
        // Verificar que la partida existe
        Partida partida = matchService.buscar(id);
        
        // Obtener username del usuario autenticado (desde SecurityContext)
        String username = org.springframework.security.core.context.SecurityContextHolder
                .getContext().getAuthentication().getName();
        
        String token = jwtService.generateMatchToken(id, username);
        
        MatchTokenResponse response = new MatchTokenResponse(
                id,
                token,
                24 * 60 * 60 // expiración en segundos (igual que JWT normal)
        );
        
        return ResponseEntity.ok(response);
    }
}