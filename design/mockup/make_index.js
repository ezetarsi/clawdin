// Genera index.html: una página autónoma (sin internet) que lleva adentro el fragmento del widget
// clawd_face_v2.widget.html con las variables CSS mínimas para modo claro y oscuro.
// El widget es la fuente de verdad: si lo editás, volvé a correr este script.
// Uso: node design/mockup/make_index.js
const fs=require('fs'),path=require('path');
const WIDGET=path.join(__dirname,'clawd_face_v2.widget.html'),INDEX=path.join(__dirname,'index.html');
const frag=fs.readFileSync(WIDGET,'utf8').trim();
const page=`<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Cara de Clawdin</title>
<meta name="description" content="Mockup interactivo de la cara de Clawdin en la pantalla AMOLED redonda de 466 px. Funciona sin conexión.">
<style>
:root{
  color-scheme:light;
  --page:#faf9f5;
  --surface-1:#f0eee6;
  --text-primary:#141413;
  --text-secondary:#5e5d59;
  --text-muted:#87867f;
  --bg-accent:#d97757;
  --text-accent:#ffffff;
  --border-accent:#b8452a;
  --btn-bg:#ffffff;
  --btn-border:#d1cfc5;
  --btn-hover:#f5f4ee;
}
@media (prefers-color-scheme: dark){
  :root:not([data-theme="light"]){
    color-scheme:dark;
    --page:#1f1e1d;
    --surface-1:#262624;
    --text-primary:#f0eee6;
    --text-secondary:#c2c0b6;
    --text-muted:#9c9a92;
    --bg-accent:#d97757;
    --text-accent:#141413;
    --border-accent:#f2a08a;
    --btn-bg:#30302e;
    --btn-border:#4a4945;
    --btn-hover:#3a3937;
  }
}
:root[data-theme="dark"]{
  color-scheme:dark;
  --page:#1f1e1d;
  --surface-1:#262624;
  --text-primary:#f0eee6;
  --text-secondary:#c2c0b6;
  --text-muted:#9c9a92;
  --bg-accent:#d97757;
  --text-accent:#141413;
  --border-accent:#f2a08a;
  --btn-bg:#30302e;
  --btn-border:#4a4945;
  --btn-hover:#3a3937;
}
*{box-sizing:border-box}
html,body{margin:0;background:var(--page);color:var(--text-primary)}
body{font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;padding:16px;overflow-x:hidden}
main{max-width:720px;margin:0 auto}
.sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
button{font:inherit;font-size:13px;padding:4px 10px;border-radius:8px;border:1px solid var(--btn-border);background:var(--btn-bg);color:var(--text-primary);cursor:pointer}
button:hover{background:var(--btn-hover)}
button:focus-visible{outline:2px solid var(--bg-accent);outline-offset:2px}
</style>
</head>
<body>
<main>
<!-- widget:inicio (generado por make_index.js a partir de clawd_face_v2.widget.html; no editar a mano) -->
${frag}
<!-- widget:fin -->
</main>
</body>
</html>
`;
fs.writeFileSync(INDEX,page);
console.log('escrito',INDEX,page.length,'bytes');
