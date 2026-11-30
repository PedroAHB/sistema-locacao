// Horímetro: uma leitura que sobe muito de uma vez (mais que o limite combinado, hoje 100 h) só é gravada com a marcação
// "Confirmo esta leitura". O servidor confere sempre; este código só MOSTRA a caixa quando o número digitado passa do
// limite (e a deixa obrigatória), para ninguém precisar errar uma vez para descobrir que ela existe.
//
// Como ligar numa tela: no campo do horímetro, data-horimetro-atual="<leitura de referência>" (vazio = sem referência,
// a caixa não aparece); dentro do mesmo <form>, um bloco com data-confirma-leitura (e data-limite-salto="100"),
// começando escondido (style="display:none"), com a caixa de marcar dentro.
(function(){
  function atualizar(form){
    var bloco = form.querySelector('[data-confirma-leitura]');
    if(!bloco) return;
    var limite = parseFloat(bloco.getAttribute('data-limite-salto'));
    if(!isFinite(limite)) limite = 100;
    var salto = false;
    form.querySelectorAll('input[data-horimetro-atual]').forEach(function(campo){
      var referencia = parseFloat(String(campo.getAttribute('data-horimetro-atual')).replace(',', '.'));
      var valor = parseFloat(String(campo.value).replace(',', '.'));
      if(isFinite(referencia) && isFinite(valor) && valor - referencia > limite) salto = true;
    });
    var caixa = bloco.querySelector('input[type="checkbox"]');
    bloco.style.display = salto ? '' : 'none';
    if(caixa){
      caixa.required = salto;
      if(!salto) caixa.checked = false;
    }
  }
  document.addEventListener('input', function(ev){
    var campo = ev.target;
    if(campo && campo.matches && campo.matches('input[data-horimetro-atual]') && campo.form) atualizar(campo.form);
  });
  // a tela da OS troca a unidade (e a leitura de referência) por JavaScript: reavalia quando isso acontece
  document.addEventListener('horimetro-referencia-mudou', function(ev){
    if(ev.target && ev.target.form) atualizar(ev.target.form);
  });
})();
