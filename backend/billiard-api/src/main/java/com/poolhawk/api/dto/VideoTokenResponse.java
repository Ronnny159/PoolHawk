package com.poolhawk.api.dto;

public record VideoTokenResponse(
        String filename,
        String token,
        String videoUrl,  // URL completa con token: /api/v1/analysis/video/UUID.ext?token=xxx
        int expiresInSeconds
) {
}