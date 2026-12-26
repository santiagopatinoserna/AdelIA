# Rediseño de diciembre de 2026 (más moderno, más fácil)

Pedido de Santiago el 26 de diciembre de 2026, al publicar Día a día: «me gustaría mejorar el
diseño. Más moderno. Fácil de utilizar», y después «empieza el rediseño profundo». Es un rediseño
de presentación: ninguna función, ruta, llamada a la API ni texto clínico cambia. Capturas antes y
después (390x844 y 1440x900, claro y oscuro) en
`~/.hermes-personal/adelia_capturas/rediseno_26dic/`, sacadas con
`apps/web/scripts/redesign/rediseno.shots.ts`.

## Lo que más restaba (mirando las capturas «antes»)

1. **Guardar y Preguntar eran un hueco.** En el móvil quedaban unos 400 px vacíos entre «Más» y el
   campo; lo que se toca («Hoy», «Más») estaba arriba, lejos del pulgar. En escritorio el saludo
   flotaba en medio y «Grabar la consulta» sola en la esquina.
2. **El campo no parecía el centro.** Tres cajas sueltas (clip, campo, micro), cada una con su
   borde, en una banda de otro color y de otro ancho que la columna.
3. **Todo tenía caja.** El engranaje, «Grabar la consulta», el clip, el micro, «Hoy», el idioma:
   el mismo filete en todo aplana la jerarquía, y nada destaca porque todo está enmarcado.
4. **La acción principal de la portada parecía apagada.** «Preguntar» sin texto se pintaba gris,
   como cualquier botón secundario.
5. **Historial abría con una sugerencia** en una caja ámbar (cuatro líneas a 390 px) antes que el
   título: lo primero que leía no era lo suyo.
6. **No había una escala.** El título de pantalla medía 23 px en Guardar e Historial y 36 en Día a
   día; las fechas de Historial iban en serif, como títulos.
7. **Escritorio era el móvil estirado.** Columnas de 630 a 770 px en el centro de 1440; la lista
   de Día a día muy por debajo del pliegue; el campo de Guardar a 800 px del saludo.
8. **La cabecera de escritorio pesaba a la derecha:** buscador con caja, idioma en tres botones
   con ES relleno del verde de actuar y engranaje con caja, frente a tres enlaces finos.
9. **En la barra inferior la sección activa solo cambiaba de color.**
10. **Los ejemplos de Preguntar eran citas en cursiva subrayadas**, distintas de las sugerencias
    de la portada para lo mismo: se leían como texto, no como algo que se toca.
11. **El alta tenía los campos a 14 px** (iOS amplía la página al tocarlos), dentro de una
    tarjeta que en el móvil quitaba 50 px de ancho.
12. **La portada no enseñaba Día a día.**

## Dirección

- **Tipografía.** Fraunces solo en el título de cada pantalla, casi siempre el nombre del bebé
  (30 px en el móvil, 36 en escritorio); todo lo demás en Hanken, en tres pasos.
- **Espaciado.** 20 px de margen en el móvil y ritmo de 8; las partes se separan por aire. En
  escritorio, dos columnas donde hay dos cosas (portada, Día a día, Historial).
- **Superficies.** Como mucho una tarjeta por pantalla; lo secundario sin caja; el campo es una
  sola cápsula con el clip, el texto y el micro dentro.
- **Navegación.** El menú de tres, con una píldora tras la sección activa; cabecera de escritorio
  ligera, con el idioma en un desplegable.
- **Movimiento.** Solo responde a lo que hace (pulsar, abrir, marcar), en 120 a 200 ms; con
  movimiento reducido no se mueve nada.

## Decisiones

- **Guardar en el móvil sigue leyéndose desde arriba.** Bajar el saludo junto al campo cerraría el
  hueco del punto 1, pero «Hoy» tiene que quedar en la mitad de arriba (`e2e/today-card.spec.ts`)
  y la prueba de usabilidad del 2026-11-11 ya descartó el blanco sobre el saludo en tableta. En
  escritorio (desde 1024 px) saludo, «Hoy», «Más» y campo forman un solo grupo centrado.
- **La sugerencia de Historial (punto 5) se queda encima del título**, pero ya no es una caja: es
  una línea de texto con su enlace y su aspa. Debajo del título separaría el título de lo primero
  que anotó (`e2e/redesign-screens.spec.ts` lo mide).
- **Día a día sigue bajo «Más».** Las capturas no dan motivo para moverlo; el menú se queda en
  Guardar, Historial y Preguntar. En la portada entra como un bloque propio: una línea, una
  imagen de su primera pantalla (sin números, que la portada no conoce) y un botón que abre la
  página real con Lucía, por el mismo espacio de invitado que «Grabar la consulta». En el móvil
  queda pasado el primer pantallazo; en escritorio, al lado de la pregunta, bajo la historia de
  Lucía.
- **Bibliotecas.** Solo las que se usan: `class-variance-authority` (variantes del botón sobre las
  clases `ad-btn-*` que ya leen las pruebas) y `clsx` (`cn()`), las dos MIT. `tailwind-merge` se
  probó y se quitó: añadía 9,7 kB comprimidos a la portada, Guardar y Preguntar para resolver un
  único choque de clases, que se resolvió en el componente. No se añaden Radix, vaul ni sonner:
  ninguna pantalla de este rediseño tiene un diálogo, un cajón ni un aviso nuevo que las necesite,
  y un proveedor más en el layout es justo lo que provocó el DOM duplicado de 7adb21c.
- **Día a día en la portada va después del aviso de cookies.** El aviso está justo bajo el primer
  pantallazo para que se vea sin buscarlo (`components/analytics.tsx`); en escritorio Día a día
  sube a la columna de la derecha con la rejilla de la página.
