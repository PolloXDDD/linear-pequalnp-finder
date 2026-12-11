# Búsqueda de una máquina multicinta que decida SAT en tiempo lineal

El objetivo es obtener una tabla de transiciones concreta, una constante natural `C` y una prueba verificable en Lean 4. La prueba tiene que cubrir **todas las entradas binarias**. En una palabra de longitud `n`, la máquina debe detenerse en como máximo `C × (n + 1)` transiciones y aceptar exactamente cuando la palabra codifica una fórmula CNF satisfacible. Encontrar esa máquina implicaría **P = NP**. La búsqueda puede continuar sin encontrarla.

## Qué se ejecuta

- **Simulación de máquinas.** El ejecutable `explore` enumera descripciones de máquinas, entradas y presupuestos de pasos. Ejecuta las transiciones según el mismo modelo que usa el certificado. Cada máquina tiene un número finito de cintas, estados y reglas. La enumeración permite que el tamaño de las máquinas crezca sin una cota común. Un lote solo observa prefijos finitos de las ejecuciones. [Modelo](Model.lean) · [Explorador](Explorer.lean)
- **Búsqueda universal de Levin.** El índice `i` tiene longitud de código gamma `L = 2 floor(log₂(i + 1)) + 1`. En la fase `j ≥ L` recibe `2^(j − L)` unidades de presupuesto. Se prueban tanto descripciones literales de certificados como programas Brainfuck que producen esas descripciones. El verificador comprueba la prueba contra la máquina y la constante incluidas en el propio candidato. Solo una aceptación del núcleo de Lean genera `found.json`. [Planificador](search.py) · [Verificador](Checker.lean) · [Formato del certificado](CERTIFICATES.md)
- **Cobertura.** El teorema `Schedule.coverage` demuestra que para cada índice y cada presupuesto finito existe una fase que se los asigna. La prueba se refiere al planificador matemático. La batería de pruebas contrasta las primeras 16 fases implementadas en Python con el enumerador de Lean. Un presupuesto del buscador cuenta instrucciones del generador y *heartbeats* del núcleo. La cota lineal del certificado cuenta transiciones de la máquina propuesta. [Teorema](Schedule.lean) · [Prueba comparativa](tests/test_reference_schedule.py)

## Modelo de entrada

Cada cláusula empieza por `100`. Cada literal lleva el signo `010` (positivo) o `011` (negativo), seguido del nombre binario de su variable, con `000` por cada bit cero y `001` por cada bit uno. Una máquina correcta acepta la palabra vacía (conjunción vacía), rechaza `100` (una cláusula vacía) y rechaza cualquier palabra mal formada. Lean demuestra que decodificar una fórmula codificada devuelve la fórmula original. Las cintas son infinitas en ambas direcciones. Un paso consulta todas las cabezas y aplica una regla simultáneamente. [Definiciones y pruebas](Model.lean)

## GitHub Actions y reanudación

El flujo se programa diariamente a las **01:23 UTC** y admite ejecución manual. Cada trabajo de búsqueda tiene un límite de seis horas. El plazo de cómputo termina 5 h 55 min después del primer paso e incluye la preparación de Lean. Durante el tiempo restante, el explorador de máquinas y el buscador de certificados trabajan en paralelo. El buscador puede emplear todo ese tiempo en los turnos que alcance. Una prueba aceptada termina la sesión antes. [Límite de los runners alojados por GitHub](https://docs.github.com/en/actions/reference/limits)

El flujo publica el primer avance después de aproximadamente un minuto y guarda los dos cursores cada cinco minutos en la rama `levin-progress`. Al terminar publica un último avance. El resumen de la ejecución enlaza esa instantánea. La carpeta `runs/<huella>` mantiene los cursores correspondientes a una versión del código y del verificador. Los lotes de una misma versión retoman esos cursores. [Ejecuciones](https://github.com/PolloXDDD/A/actions/workflows/search.yml) · [Progreso guardado](https://github.com/PolloXDDD/A/tree/levin-progress)

La enumeración carece de fase final. Su avance real depende de que Actions siga habilitado, disponga de recursos y publique cada lote. GitHub puede retrasar ejecuciones programadas y deshabilitar la programación de repositorios públicos tras 60 días sin actividad. Para un certificado cuya comprobación necesita más tiempo o memoria que un trabajo alojado, hace falta reanudar la búsqueda en un equipo con esos recursos. También es necesario que la demostración sea expresable en el lenguaje de certificados admitido. [Condiciones de los eventos programados](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)

## Reproducir localmente

Se requiere Linux, Python 3.10 o posterior y Lean 4.19.0 con Lake. Desde la raíz del repositorio:

```sh
lake build
lake env .lake/build/bin/checkcert --self-test
lake env python3 -m unittest discover -s tests -v
.lake/build/bin/explore 0 1048576
lake env python3 search.py --state-dir /tmp/sat-levin --steps 200000 --seconds 90
```

Repetir el último comando reanuda el cursor. Si ya existe un certificado en el directorio, el buscador lo vuelve a comprobar. En una máquina propia se pueden omitir los dos límites de lote para continuar hasta encontrar una prueba o interrumpir el proceso.

## Procedencia de las implementaciones

El intérprete de programas adapta el código de Polylog, con licencia MIT. La implementación publicada por Polylog busca testigos para instancias individuales. Aquí el programa emite los datos necesarios para demostrar un resultado universal. El enumerador de fases en Lean incorpora `phaseList` de *soa-lean* (Apache 2.0) y adapta su teorema de pertenencia a la biblioteca estándar de Lean 4.19. Las adaptaciones, el modelo de SAT y el verificador de este repositorio no cuentan con una revisión independiente de los autores originales. [Código de Polylog](https://github.com/polylog-cs/universal-search/blob/db3df1526133064c6ccbed1870e024d8f7c779c7/code/universal_search.py) · [Implementación de fases en Lean](https://github.com/emberian/soa-lean/blob/3dd0dac5878c0277788fbfef7556a99f0b9f837a/SOA/Solomonoff/Search/Levin.lean#L352-L383)
