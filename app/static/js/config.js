// Configurações: mostra e esconde a importação de backup.
// (Antes ficava dentro de app/templates/config.html; foi para um arquivo próprio na Fase 6.)
(function(){
  var btn = document.getElementById('btn-mostrar-importar');
  var bloco = document.getElementById('bloco-importar');
  if(!btn) return;
  btn.addEventListener('click', function(){
    bloco.style.display = bloco.style.display === 'none' ? 'block' : 'none';
  });
})();
