# Búsqueda de una máquina multicinta que decida SAT en tiempo lineal

<!-- sat-search-status:start -->
## Estado de la búsqueda

Hasta esta instantánea, la búsqueda de esta versión sigue sin certificado.

- Búsqueda de Levin en la fase **83**, índice **3831917000159**.
- El explorador de máquinas multicinta seguirá en el índice **20022261972992**.
- Último punto de guardado el 2026-12-31 22:06:01 UTC. [Abrir la instantánea](https://github.com/PolloXDDD/linear-pequalnp-finder/tree/4a4895a829709e733e37bf24e4732a52cab888ac/runs/b7bd68ecc531279809dd00745d10d6419f22079990408b7dc88cbaad88002b77)

<!-- sat-search-status:end -->

El objetivo es obtener una tabla de transiciones concreta, una constante natural `C` y una prueba verificable en Lean 4. La prueba tiene que cubrir **todas las entradas binarias**. En una palabra de longitud `n`, la máquina debe detenerse en como máximo `C × (n + 1)` transiciones y aceptar exactamente cuando la palabra codifica una fórmula CNF satisfacible. Encontrar esa máquina implicaría **P = NP**. La búsqueda puede continuar sin encontrarla.

## Qué se ejecuta

- **Simulación de máquinas.** El ejecutable C++20 `explore-cpp` enumera descripciones de máquinas, entradas y presupuestos de pasos. Ejecuta las transiciones según el mismo modelo que usa el certificado. Cada máquina tiene un número finito de cintas, estados y reglas. La enumeración permite que el tamaño de las máquinas crezca sin una cota común. Un lote solo observa prefijos finitos de las ejecuciones. [Modelo](Model.lean) · [Simulador C++](native/explore.cpp) · [Referencia en Lean](Explorer.lean)
- **Búsqueda universal de Levin.** El índice `i` tiene longitud de código gamma `L = 2 floor(log₂(i + 1)) + 1`. En la fase `j ≥ L` recibe `2^(j − L)` unidades de presupuesto. Se prueban tanto descripciones literales de certificados como programas Brainfuck que producen esas descripciones. El verificador comprueba la prueba contra la máquina y la constante incluidas en el propio candidato. Solo una aceptación del núcleo de Lean genera `found.json`. [Motor C++](native/search.cpp) · [Control y reanudación](search.py) · [Verificador](Checker.lean) · [Formato del certificado](CERTIFICATES.md)
- **Cobertura.** El teorema `Schedule.coverage` demuestra que para cada índice y cada presupuesto finito existe una fase que se los asigna. La prueba se refiere al planificador matemático. La batería de pruebas contrasta las primeras 16 fases implementadas en Python con el enumerador de Lean. Un presupuesto del buscador cuenta instrucciones del generador y *heartbeats* del núcleo. La cota lineal del certificado cuenta transiciones de la máquina propuesta. [Teorema](Schedule.lean) · [Prueba comparativa](tests/test_reference_schedule.py)

## Motor C++20

GitHub Actions compila los dos motores con optimización `-O3`. C++ procesa bloques de turnos de Levin, interpreta los generadores y simula las máquinas multicinta. Python controla el plazo, guarda el estado de las cintas y pasa los candidatos al verificador. Los índices que exceden el rango nativo se procesan con la implementación de precisión arbitraria en Python o Lean. El lector de cursores permite continuar las búsquedas iniciadas con las versiones anteriores. La cinta del generador usa páginas dispersas de 4096 bytes, con ceros implícitos, y la salida se conserva en bytes ASCII. El lector convierte en flujo los cursores JSON históricos, sin construir un diccionario por celda. El guardado atómico escribe una página cada vez, sin copiar toda la cinta. No se cambia el orden, presupuesto, semántica de la máquina ni la condición de aceptación. La versión nueva puede leer los puntos de guardado históricos; una versión antigua no puede leer el nuevo formato compacto. El consumo de memoria sigue dependiendo del tamaño de la cinta visitada y de la salida.

El motor descarta programas sin salida y bucles simples cuya condición de salida es inalcanzable. Al examinar una descripción, también puede descartar máquinas con constante cero o sin reglas para comenzar con blanco, cero y uno en la primera cinta. Lean demuestra que toda máquina certificada satisface estos dos requisitos. Las pruebas comparan los resultados del motor nativo con las implementaciones de referencia. [Condiciones necesarias](native/Initial.lean) · [Filtro](native/proofshape.hpp) · [Pruebas](.github/scripts/tests/)

## Modelo de entrada

Cada cláusula empieza por `100`. Cada literal lleva el signo `010` (positivo) o `011` (negativo), seguido del nombre binario de su variable, con `000` por cada bit cero y `001` por cada bit uno. Una máquina correcta acepta la palabra vacía (conjunción vacía), rechaza `100` (una cláusula vacía) y rechaza cualquier palabra mal formada. Lean demuestra que decodificar una fórmula codificada devuelve la fórmula original. Las cintas son infinitas en ambas direcciones. Un paso consulta todas las cabezas y aplica una regla simultáneamente. [Definiciones y pruebas](Model.lean)

## GitHub Actions y reanudación

Cada seis horas GitHub programa una búsqueda independiente, a las **01:23, 07:23, 13:23 y 19:23 UTC**. También se puede iniciar manualmente. Si la sesión anterior sigue activa, GitHub deja la siguiente en espera y ambas usan el progreso guardado. Cada trabajo de búsqueda tiene un límite de seis horas. El plazo de cómputo termina 5 h 55 min después del primer paso e incluye la preparación de Lean. Durante el tiempo restante, el explorador de máquinas y el buscador de certificados trabajan en paralelo. El buscador puede emplear todo ese tiempo en los turnos que alcance. Una prueba aceptada termina la sesión antes. El intervalo real entre sesiones depende de la hora de inicio y de la cola de GitHub. [Límite de los runners alojados por GitHub](https://docs.github.com/en/actions/reference/limits)

La portada de `main` muestra el último avance disponible. La búsqueda solicita una actualización al guardar su primer avance y aproximadamente cada media hora mientras trabaja. La portada también tiene su propio horario y se actualiza al terminar una ejecución. Si aparece un candidato, el publicador vuelve a comprobar la prueba con Lean y enlaza la máquina, la constante y los bits del certificado desde la portada. [Publicación del progreso](https://github.com/PolloXDDD/linear-pequalnp-finder/actions/workflows/progreso.yml)

El flujo publica el primer avance después de aproximadamente un minuto y guarda los dos cursores cada cinco minutos en la rama `levin-progress`. Al terminar publica un último avance. El resumen de la ejecución enlaza esa instantánea. La carpeta `runs/<huella>` mantiene los cursores correspondientes a una versión del código y del verificador. Los lotes de una misma versión retoman esos cursores. [Ejecuciones](https://github.com/PolloXDDD/linear-pequalnp-finder/actions/workflows/search.yml) · [Progreso guardado](https://github.com/PolloXDDD/linear-pequalnp-finder/tree/levin-progress)

El límite de 35 días de GitHub se aplica a cada ejecución de un flujo. El progreso acumulado en Git pasa de una ejecución a la siguiente. [Límites de GitHub Actions](https://docs.github.com/en/actions/reference/limits)

La enumeración carece de fase final. Su avance real depende de que Actions siga habilitado, disponga de recursos y publique cada lote. GitHub puede retrasar ejecuciones programadas y deshabilitar la programación de repositorios públicos tras 60 días sin actividad. Para un certificado cuya comprobación necesita más tiempo o memoria que un trabajo alojado, hace falta reanudar la búsqueda en un equipo con esos recursos. También es necesario que la demostración sea expresable en el lenguaje de certificados admitido. [Condiciones de los eventos programados](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)

## Reproducir localmente

La ejecución local requiere Linux, Make, un compilador C++20, Python 3.10 o posterior y Lean 4.19.0 con Lake. Ejecuta estos comandos desde la raíz del repositorio.

```sh
lake build
make -j2 native
lake env lean native/Initial.lean
lake env .lake/build/bin/checkcert --self-test
lake env python3 -m unittest discover -s tests -v
lake env python3 -m unittest discover -s .github/scripts/tests -v
.lake/build/bin/explore-cpp 0 1048576
lake env python3 search.py --native --state-dir /tmp/sat-levin --steps 200000 --seconds 90
```

Repetir el último comando reanuda el cursor. Si ya existe un certificado en el directorio, el buscador lo vuelve a comprobar. En una máquina propia se pueden omitir los dos límites de lote para continuar hasta encontrar una prueba o interrumpir el proceso.

## Procedencia de las implementaciones

El intérprete de programas adapta el código de Polylog, con licencia MIT. La implementación publicada por Polylog busca testigos para instancias individuales. Aquí el programa emite los datos necesarios para demostrar un resultado universal. El enumerador de fases en Lean incorpora `phaseList` de *soa-lean* (Apache 2.0) y adapta su teorema de pertenencia a la biblioteca estándar de Lean 4.19. Las adaptaciones, el modelo de SAT y el verificador de este repositorio no cuentan con una revisión independiente de los autores originales. [Código de Polylog](https://github.com/polylog-cs/universal-search/blob/db3df1526133064c6ccbed1870e024d8f7c779c7/code/universal_search.py) · [Implementación de fases en Lean](https://github.com/emberian/soa-lean/blob/3dd0dac5878c0277788fbfef7556a99f0b9f837a/SOA/Solomonoff/Search/Levin.lean#L352-L383)
