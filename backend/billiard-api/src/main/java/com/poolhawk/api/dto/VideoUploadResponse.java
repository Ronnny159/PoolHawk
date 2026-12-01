package com.poolhawk.api.dto;

public record VideoUploadResponse(
        String filename,        // nombre físico (UUID.ext)
        String originalFilename, // nombre original del archivo subido
        String filePath,        // URL relativa para acceder al video (/api/v1/analysis/video/UUID.ext)
        long fileSize,
        String message
) {
}