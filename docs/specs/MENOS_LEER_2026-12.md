# AdelIA se usa sin leer (2026-12-26)

«Me parece que no es intuitivo, hay que leer demasiado… Toda AdelIA. Debe ser intuitivo, con
diseño fácil de utilizar, sin tanto leer como actualmente» (Santiago, 2026-12-26).

Quien la usa tiene un bebé en un brazo, el móvil en la otra mano y ningún tiempo. Este trabajo
quita y sustituye texto; no recoloca pantallas. Lo clínico y lo legal no se toca (ver abajo).

## Cómo se mide

`apps/web/scripts/redesign/menosleer.shots.ts`, la misma cuenta y los mismos datos antes y después
(Nora, 7 meses, con tomas, una temperatura, cuatro hitos marcados, un informe y siete vacunas sin
anotar). Chrome sin ventana, 390x844 y 1440x900, claro, español.

- **Palabra**: un trozo sin espacios con al menos una letra o cifra, que se ve: su caja tiene
  tamaño y no está recortada a un píxel (las etiquetas `sr-only` no cuentan). Cuentan también el
  texto de ayuda de un campo vacío y la opción elegida de un desplegable.
- **Primera pantalla**: las palabras cuya caja toca los primeros 844 px (900 en escritorio).
- **Altura**: la del documento, en px CSS. El encargo hablaba de «5.620 px, unas siete pantallas»
  para Día a día: eran px de la captura a 2x. En px CSS eran 2.810, 3,3 pantallas.

Las capturas están en `~/.hermes-personal/adelia_capturas/menos_leer_26dic/{antes,despues}/`, con
un `cuentas-*.json` por grupo. «Después» añade Día a día y portada en inglés y francés, y cada
pantalla en oscuro.

## Antes y después

Palabras en la primera pantalla / palabras en toda la página / altura en px.

| Pantalla | 390 antes | 390 después | Cambio (página) | 1440 antes | 1440 después |
|---|---|---|---|---|---|
| Portada | 118 / 221 / 1603 | 112 / 167 / 1449 | −24 % | 195 / 221 / 1102 | 141 / 167 / 1077 |
| Alta | 55 / 55 / 844 | 37 / 37 / 844 | −33 % | 55 / 55 / 900 | 37 / 37 / 900 |
| Entrar | 33 / 33 / 844 | 18 / 18 / 844 | −45 % | 33 / 33 / 900 | 18 / 18 / 900 |
| Anotar (antes Guardar) | 39 / 39 / 844 | 45 / 45 / 844 | +15 % | 42 / 42 / 900 | 48 / 48 / 900 |
| Día a día | 83 / 345 / 2810 | 83 / 236 / 1836 | −32 % | 182 / 348 / 1708 | 239 / 239 / 921 |
| Historial | 83 / 87 / 980 | 74 / 74 / 958 | −15 % | 90 / 90 / 900 | 77 / 77 / 900 |
| Preguntar | 51 / 51 / 844 | 52 / 52 / 844 | +2 % | 54 / 54 / 900 | 55 / 55 / 900 |
| Ajustes | 85 / 214 / 2009 | 63 / 121 / 1425 | −43 % | 116 / 217 / 1713 | 83 / 124 / 1221 |

En otros idiomas, a 390:

| Pantalla | Antes | Después |
|---|---|---|
| Portada en | 130 / 230 / 1579 | 123 / 177 / 1426 |
| Portada fr | 130 / 232 / 1630 | 124 / 185 / 1451 |
| Día a día en | 83 / 331 / 2763 | 83 / 234 / 1818 |
| Día a día fr | 88 / 365 / 2820 | 84 / 246 / 1846 |
| Anotar en / fr | 39 / 40 | 45 / 45 |

Día a día pasa de 3,3 a 2,2 pantallas de móvil, y en escritorio todo su texto cabe en la
primera (921 px de página en una ventana de 900). Su primera pantalla en el móvil sigue siendo
nombre, edad, las dos cifras y el juego, y ahora empieza «Para hoy».

## Lo que no llega a la mitad, y por qué

La meta era la mitad de palabras en las pantallas de cuenta y en la portada. No se llega en
ninguna contando todo. Contando solo lo que se podía tocar:

- **Ajustes**: 84 palabras son el consentimiento de medición (AEPD) y la zona de borrado (art. 17
  RGPD), intactas. El resto pasa de 130 a 37 (−72 %).
- **Portada**: 98 palabras no se tocan: el consentimiento al preguntar (21), el pie legal (26),
  lo que queda de la entradilla (18: «IA» en el título, «guías de pediatría, con la fuente» y «No
  sustituye a tu pediatra», AI Act art. 50) y dos preguntas de ejemplo que manda la API de la
  demo (33). El resto pasa de 123 a 69 (−44 %). Las preguntas largas («Con su edad, la lactancia
  y lo que indicó su pediatra…») son de `apps/api/adelia/demo/fixture.py`, fuera de este trabajo.
- **Alta**: 12 palabras son la nota de privacidad («Solo se guarda en tu cuenta…»). Lo demás son
  etiquetas de un formulario de cinco campos, que no se quitan. Del resto, 43 → 25 (−42 %).
- **Entrar**: 18 palabras: el título, la línea de cifrado, el texto del campo y el botón. −45 %.
- **Anotar sube 6** y **Preguntar 1**: la cuarta pestaña («Día a día», 3 palabras en cada
  pantalla del panel) y el nombre de «Más», que ahora dice qué hay dentro («Visita, perfiles y
  más», 3 más). Es el precio de no tener que buscar Día a día ni abrir «Más» para saber qué hay.

## Pantalla a pantalla

**Portada.** Fuera la primera frase de la entradilla («Anota, sube sus informes y pregunta»: lo
dicen el campo y el botón de debajo) y la frase que explicaba Día a día (queda para el lector de
pantalla; el bloque se explica con la tarjeta de Lucía). El juego de ejemplo se queda en su
primera frase. «Grabar la consulta con el médico» pasa a «Grabar la consulta», como en el panel.

**Alta.** Fuera el subtítulo («Con su nombre y su fecha de nacimiento, las respuestas se ajustan a
su edad. Puedes hacerlo luego.»): el título pregunta y «Ahora no» dice que se puede dejar.

**Entrar.** Fuera la instrucción («Escribe tu correo y te enviamos un enlace…»): el título, el
campo y «Enviarme el enlace» lo dicen. La etiqueta «Correo electrónico» queda solo para el lector
de pantalla: el título ya dice «email» y el campo enseña un sobre y tu@email.com.

**Anotar (antes Guardar).** «Guardar» se lee como el botón de un formulario; «Anotar» es lo que
hace: apuntar una toma, una fiebre, un informe. En francés ya era «Noter»; en inglés «Log». Fuera
el «Por ejemplo» encima de los ejemplos. «Más» pasa a «Visita, perfiles y más», y cada fila de
dentro lleva su icono. Día a día sale de «Más».

**Día a día.** Es la cuarta pestaña. El día que cumple meses, la edad lo dice («Hoy cumple 7 meses»)
en vez de una línea más; la cuenta atrás hasta la siguiente lista se va (el título plegado de «Lo
que viene» ya dice cuál es). Las dos cifras son ya los botones que estrechan la lista, y un chip
(«Por aprender ✕») la devuelve entera: fuera la fila Todo / Ya sabe / Por aprender, que repetía las
cifras. La lista va por áreas plegadas, cada una con un punto por línea y «1 de 3». Fuera «Toca lo
que ya hace» y «Lo que marcas queda anotado en su historial»; se queda «Sin marcar no quiere decir
que no lo haga», porque una línea sin marcar nunca es un veredicto. «¿Hace algo nuevo que no está en
la lista? Cuéntamelo» pasa a un botón, «Anotar algo nuevo», con el verbo de la pestaña.

**Historial.** Un hito marcado se ve con una marca en vez de la hora y sin el «Ya lo hace:» que
repetía cada fila (queda para el lector de pantalla). Las tarjetas de aviso son preguntas cortas
(«¿Cómo va su curva de crecimiento?»). Sin nada guardado: una línea y un botón («Todavía no hay
nada guardado.» y «Anotar lo primero»), en vez de bienvenida y tres pasos.

**Preguntar.** Ya estaba corta; las sugerencias vienen de la API. Solo cambia la barra.

**Ajustes.** Cada apartado es una fila: el nombre y su control. Fuera los párrafos que explicaban
la exportación, el idioma, la instalación y el cierre de sesión. «Ajustes de cuenta» pasa a
«Ajustes», «Tus datos, contigo» a «Tus datos», «Descargar todos mis datos» a «Descargar» (su
nombre para el lector de pantalla sigue siendo el largo), «Ver planes y suscribirme» a «Ver
planes» y la prueba es «Prueba gratis hasta el 25 de enero de 2027.»

## Lo que no se tocó

Clínico y legal, visible, sin plegar y sin atenuar, en la misma forma:

- «AdelIA no sustituye a tu pediatra. Verifica con tu médico…» bajo el campo de Anotar y Preguntar.
- La entradilla de la portada con «IA», las guías con la fuente y «No sustituye a tu pediatra».
- El pie de la portada («Herramienta de documentación personal de salud…») y sus enlaces legales.
- El consentimiento al preguntar en la portada y «Más en Privacidad».
- En Día a día: la frase de los CDC bajo la lista («coméntalo con su pediatra sin esperar…»), el
  consejo entero (algunos son avisos: «no lo zarandees nunca»), el descargo («No son una prueba
  ni sustituyen a su pediatra») y la fuente con su enlace.
- En Ajustes: el consentimiento de medición y la zona de borrado.
- En Alta: «Solo se guarda en tu cuenta. Puedes cambiarlo o borrarlo cuando quieras.»
- Las respuestas, banderas rojas, «Cuándo ir al médico» y fuentes de cada respuesta: nada de
  `apps/api` ha cambiado.

## Tamaño de los toques

Los tres enlaces pequeños de Día a día («Cuéntamelo», 18 px; la fuente de los CDC, 18 px; «Anotar»
en la fila de vacunas, 24 px) se arreglaron a la vez en `main` (`a6f19d7`). Esta rama trae aquel
arreglo tal cual (`ad-tap-wrap`, `ad-tap-inline` y los `data-testid` que piden las suites de
producción), con su prueba de 44 px sin cambiar: «Cuéntamelo» es ahora el botón «Anotar algo
nuevo», que la pasa igual. La cabecera de escritorio con cuatro pestañas cabe a 768 y a 900 px
sin cortar palabras (`e2e/redesign-screens.spec.ts`).

## Pendiente

- La batería de usabilidad de producción (`e2e-prod/usability/budgets.json`) pone techo a la
  primera pantalla del panel y de Día a día. La cuarta pestaña suma un toque y tres palabras en
  cada una, y el nombre de «Más» suma tres (cuatro para la invitada, «Tu cuenta y la visita»).
  Tras el despliegue `panel.*` y `daily.*` pueden salir por encima: se regeneran desde esa
  ejecución, como dice su README. Aquí no se pudo medir: esa métrica usa la invitada de
  producción.
- Las dos preguntas largas de la demo de la portada, si se quieren más cortas, se cambian en la
  API (`demo/fixture.py`), donde las mira la sesión de textos de la demo.
- `REDISENO_2026-12.md` y `HANDOFF_CLAUDE_CODE.md` hablan del menú de tres: son historia de aquel
  momento y se han dejado así.
