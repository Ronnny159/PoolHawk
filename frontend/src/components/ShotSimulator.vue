<script setup>
import { registrarTiro } from '../api/matches'
import { ref } from 'vue'
import { toast } from '../utils/toast'

const props = defineProps({
  partida: { type: Object, required: true }
})

const emit = defineEmits(['tiroRegistrado'])
const cargando = ref(false)

const avisarResultado = (resultado, fueReintento) => {
  const mensaje = resultado?.descripcion ?? 'Tiro registrado'
  const sufijo = fueReintento ? ' (idempotente)' : ''
  if (mensaje.startsWith('Falta')) {
    toast.warning(mensaje + sufijo)
  } else {
    toast.success(mensaje + sufijo)
  }
}

/**
 * Determina la bola objetivo según el equipo del jugador actual,
 * eligiendo SOLO entre las bolas que siguen en la mesa.
 * Convención: Equipo A → lisas (1-7), Equipo B → rayadas (9-15).
 * Si no quedan bolas del grupo, devuelve null (tiro sin primera bola válida).
 */
const obtenerBolaObjetivo = () => {
  const todosLosJugadores = [...(props.partida.equipoA || []), ...(props.partida.equipoB || [])]
  const jugadorActual = todosLosJugadores.find(j => j.id === props.partida.jugadorActualId)

  if (!jugadorActual) {
    console.warn('Jugador actual no encontrado en equipos, usando bola 1 por defecto')
    return 1
  }

  const esEquipoA = (props.partida.equipoA || []).some(j => j.id === jugadorActual.id)
  const enMesa = props.partida.bolasEnMesa || []
  const grupo = esEquipoA ? [1, 2, 3, 4, 5, 6, 7] : [9, 10, 11, 12, 13, 14, 15]

  // Preferir una bola del grupo que siga en la mesa.
  const disponible = grupo.find(n => enMesa.includes(n))
  if (disponible !== undefined) return disponible

  // Fallback: si bolasEnMesa no viene informada, usar la primera del grupo.
  if (enMesa.length === 0) return grupo[0]

  // No quedan bolas del grupo en la mesa.
  return null
}

const simularTiro = async (tipo) => {
  cargando.value = true

  try {
    const jugadorId = props.partida.jugadorActualId
    if (!jugadorId) throw new Error('Jugador actual no encontrado (falta jugadorActualId)')

    const bolaObjetivo = obtenerBolaObjetivo()
    
    // Si no quedan bolas del grupo, el tiro es automáticamente un fallo (sin primeraBolaTocada válida)
    if (bolaObjetivo === null) {
      toast.warning('No quedan bolas de tu grupo en la mesa. El tiro se registrará como fallo.')
    }
    
    // IMPORTANTE: eventId generado UNA SOLA VEZ por tiro. Todos los reintentos
    // del bucle comparten el mismo eventId (idempotencia transparente).
    const eventId = crypto.randomUUID()

    let payload = {
      eventId,
      jugadorId: jugadorId,
      duracionSegundos: 5,
      versionEsperada: props.partida.cantidadTiros,
      primeraBolaTocada: null,
      bolasEmbolsadas: [],
      troneras: []
    }

    if (tipo === 'FALLO') {
      // payload ya tiene null primeraBola, [] bolas, [] troneras
    } else if (tipo === 'LEGAL') {
      payload.primeraBolaTocada = bolaObjetivo
    } else if (tipo === 'EMBOLSÓ') {
      if (bolaObjetivo === null) {
        throw new Error('No se puede embolsar: no quedan bolas de tu grupo en la mesa.')
      }
      payload.primeraBolaTocada = bolaObjetivo
      payload.bolasEmbolsadas = [bolaObjetivo]
      payload.troneras = ['TOP_LEFT']
    }

    console.log(`Simulando tiro para jugador ${jugadorId} con bola objetivo ${bolaObjetivo} (Equipo ${bolaObjetivo === 1 ? 'A (Lisas)' : bolaObjetivo === 9 ? 'B (Rayadas)' : 'sin bolas'})`, payload)

    let exito = false
    let intentos = 0
    const maxIntentos = 3

    while (!exito && intentos < maxIntentos) {
      const fueReintento = intentos > 0
      try {
        const resultado = await registrarTiro(props.partida.id, payload)
        emit('tiroRegistrado')
        avisarResultado(resultado, fueReintento)
        exito = true
      } catch (error) {
        const status = error.response?.status
        const backendMessage = error.response?.data?.message
        console.error('❌ Error registrando tiro:', { status, backendMessage, payload })
        const esErrorRed = !error.response || status >= 500

        // Si el backend devuelve 400 (ej. "La bola ya fue embolsada"), no reintentamos
        // porque es un error de lógica, no de red.
        if (esErrorRed && intentos < maxIntentos - 1) {
          intentos++
          toast.warning(`Error de red. Reintentando tiro (Intento ${intentos}/${maxIntentos - 1})...`)
          await new Promise(resolve => setTimeout(resolve, 2000))
        } else {
          throw error
        }
      }
    }

    if (!exito) {
      throw new Error('No se pudo registrar el tiro tras múltiples intentos.')
    }
  } catch (error) {
    const status = error.response?.status
    const backendMessage = error.response?.data?.message || error.message
    console.error('💥 Error final registrando tiro:', { status, backendMessage, error: error.message })
    toast.error(`Error ${status || ''}: ${backendMessage}`)
  } finally {
    cargando.value = false
  }
}
</script>

<template>
  <div class="simulador">
    <h3>Panel de Control (Simulador)</h3>
    <p>Usa estos botones para simular lo que la cámara enviaría.</p>
    <div class="botones">
      <button @click="simularTiro('FALLO')" :disabled="cargando" class="btn-rojo">Fallar (No tocar bola)</button>
      <button @click="simularTiro('LEGAL')" :disabled="cargando" class="btn-gris">Tiro Legal (Sin embolsar)</button>
      <button @click="simularTiro('EMBOLSÓ')" :disabled="cargando" class="btn-verde">Embolsar Bola</button>
    </div>
  </div>
</template>

<style scoped>
.simulador { background: #1e1e1e; padding: 2rem; border-radius: 12px; margin-top: 2rem; max-width: 800px; margin-left: auto; margin-right: auto; color: white; }
h3 { margin-top: 0; color: #aaa; }
.botones { display: flex; gap: 1rem; margin-top: 1rem; }
button { flex: 1; padding: 1rem; border: none; border-radius: 8px; font-weight: bold; cursor: pointer; }
.btn-rojo { background: #ff4444; color: white; }
.btn-gris { background: #555; color: white; }
.btn-verde { background: #4ade80; color: black; }
button:disabled { opacity: 0.5; cursor: not-allowed; }
</style>