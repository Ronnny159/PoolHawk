package com.poolhawk.api.dto;

public record MatchTokenResponse(
        String matchId,
        String token,
        int expiresInSeconds
) {
}