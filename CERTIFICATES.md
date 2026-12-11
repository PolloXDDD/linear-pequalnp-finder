# Certificados verificables

Cada candidato contiene una tabla concreta, un número natural `c` y un término de prueba. El comprobador reconstruye `SatSearch.Certificate.mk machine c proof` y pide al núcleo de Lean 4.19.0 que compruebe su tipo exacto, `SatSearch.Certificate`. El campo `correct` cuantifica sobre **todas** las palabras binarias y exige una decisión correcta en a lo sumo `c * (n + 1)` transiciones, incluido el rechazo de palabras mal formadas. La máquina y la constante son datos explícitos incluso si la demostración usa lógica clásica.

Para revisar un resultado, usa el mismo commit y el compilador fijado en `lean-toolchain`. El orden de las constantes del entorno forma parte de la codificación. Estas órdenes comprueban el verificador y vuelven a comprobar los bits guardados. Sustituye `10000000` por el presupuesto del hallazgo si hace falta.

```sh
lake build checkcert
lake env .lake/build/bin/checkcert --self-test
lake env .lake/build/bin/checkcert 10000000 < certificate.bits
```

Una verificación positiva imprime la tabla como expresión de constructores de Lean y el valor de `c`. El código de salida 0 indica que se aceptó el certificado, 1 que se rechazó y 2 que se agotó algún recurso del núcleo. Los errores de instalación o de ejecución se deben resolver antes de interpretar el resultado. El presupuesto cuenta *heartbeats* internos del núcleo. La preparación del entorno, la lectura de la descripción y la revisión de dependencias se hacen por separado. Un presupuesto mayor o igual que el tamaño del espacio de valores de `USize` usa el modo sin límite interno del núcleo. Los límites físicos y de tiempo del proceso siguen vigentes.

## Formato binario

La entrada es una línea de caracteres ASCII `0` y `1`, con salto final opcional. Los campos se concatenan en el orden indicado. No se permiten bits sobrantes.

- `U(k)` consta de `k` unos y un cero.
- `N(n)` representa `n+1` en binario. Escribe `U(k)` seguido de sus `k` bits inferiores, donde `k` es el índice del bit más alto. Por ejemplo, 0, 1 y 2 se codifican como `0`, `100` y `101`.
- `L(X)` codifica una lista anteponiendo un uno a cada elemento de tipo `X` y terminando con un cero.
- Un movimiento a la izquierda, inmóvil o a la derecha usa `0`, `10` o `11`, respectivamente.
- Una regla contiene `N(source) L(N(readSymbol)) N(next) L(N(writeSymbol)) L(move)`.
- El candidato completo contiene `N(extraTapes) L(rule) N(c) term`.

Cada término empieza por una etiqueta `U(tag)`. Los índices de constantes empiezan en cero y se refieren a los nombres del entorno importado desde `Model`, ordenados por `Lean.Name.lt`. Los índices de variables son índices de De Bruijn desde cero. Un nivel de universo cerrado se representa por su altura natural `U(h)`.

| Etiqueta | Término | Campos después de la etiqueta |
| --- | --- | --- |
| 0 | Variable ligada | `N(index)` |
| 1 | Constante | `N(nameIndex) L(level)` |
| 2 | Aplicación | `term term` |
| 3 | Lambda | tipo del parámetro, cuerpo |
| 4 | Producto dependiente | dominio, codominio |
| 5 | Let | tipo, valor, cuerpo |
| 6 | Literal natural | `N(value)` |
| 7 | Sort | nivel |
| 8 | Proyección | `N(structureNameIndex) N(fieldIndex) term` |

Esta gramática cubre tablas finitas de tamaño arbitrario y términos cerrados del lenguaje indicado. Los identificadores de los ligadores, sus anotaciones de elaboración y los metadatos no son necesarios para verificar el tipo. Los literales de cadena también se pueden representar mediante constructores. Una demostración que requiere extender el entorno tendría que expresarse usando los términos admitidos en el entorno fijado.

## Base de confianza

`Checker.lean` importa el entorno compilado de `Model.lean`, crea una definición segura y llama a `Environment.addDeclCore` con comprobación de tipos activada. Después recorre las dependencias transitivas de la declaración que aceptó el núcleo. La lista permitida de axiomas es `propext`, `Classical.choice` y `Quot.sound`. La revisión abarca el tipo y el valor de la declaración e impide aceptar pruebas que dependan de `sorryAx` o de una reducción nativa asumida. La entrada describe expresiones del núcleo y tablas. No se interpreta como código fuente, táctica, plugin o comando.

La garantía depende del núcleo y la distribución fijada de Lean, sus primitivas, los módulos importados compilados de este commit y la implementación del verificador. El filtro de Python revisa la sintaxis y los índices de variables. El filtro C++ también puede descartar tablas que incumplen las condiciones iniciales demostradas en [Initial.lean](native/Initial.lean). El núcleo verifica cada candidato que pueda dar lugar a un hallazgo. El autotest comprueba un testigo positivo de `True`, intenta usarlo como certificado de SAT, prueba un término con `sorryAx` y verifica que se rechacen bits sobrantes. La enumeración por sí sola no establece la existencia de un certificado ni garantiza que una prueba matemática se pueda expresar en este sistema.
