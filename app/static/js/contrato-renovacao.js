// Contrato: prévia do novo término e da cobrança de uma renovação.
// (Antes ficava dentro de app/templates/locacoes_detalhe.html; foi para um arquivo próprio na Fase 6.)
// A conta (o novo término, com o mês de calendário e a volta ao dia original, e a cobrança: o que a devolução cobraria a mais até o novo término) é feita pelo servidor, a mesma
// da rota de renovar (GET /locacoes/{id}/renovar/previa): a tela só pergunta a cada escolha e mostra a resposta, sem uma segunda cópia da conta aqui.
(function(){
  var form = document.getElementById('form-renovar');
  if(!form) return;
  var DADOS = JSON.parse(document.getElementById("dados-da-pagina").textContent);
  var vezes = document.getElementById('renovar-vezes'), periodo = document.getElementById('renovar-periodo');
  var previa = document.getElementById('renovar-previa');
  var numeroDoPedido = 0, espera = null;
  function dinheiro(v){ return 'R$ ' + v.toLocaleString('pt-BR', {minimumFractionDigits: 2, maximumFractionDigits: 2}); }
  function mostrar(resposta){
    if(!resposta.termino){ previa.textContent = (resposta.erro || 'Não foi possível calcular agora') + ' — o novo término e a cobrança aparecem ao confirmar.'; return; }
    var v = resposta.termino.split(' ')[0].split('-');
    previa.textContent = 'Novo término: ' + v[2] + '/' + v[1] + '/' + v[0] + ' ' + resposta.termino.split(' ')[1] + ' — cobrança: ' +
      (resposta.valor ? dinheiro(resposta.valor) + ' (o que a devolução cobraria a mais)' : 'nenhuma a mais (a devolução cobra o mesmo valor até o novo término)');
  }
  function atualizar(){
    var n = parseInt(vezes.value) || 1, numero = ++numeroDoPedido;
    previa.textContent = 'Calculando…';
    fetch(DADOS.previa + '?periodo=' + encodeURIComponent(periodo.value) + '&vezes=' + n, {headers: {'Accept': 'application/json'}, credentials: 'same-origin'})
      .then(function(r){ return r.ok ? r.json() : Promise.reject(); })
      .then(function(resposta){ if(numero === numeroDoPedido) mostrar(resposta); })
      .catch(function(){ if(numero === numeroDoPedido) previa.textContent = 'Não foi possível calcular agora: o novo término e a cobrança aparecem ao confirmar.'; });
  }
  function atualizarLogo(){
    clearTimeout(espera);
    espera = setTimeout(atualizar, 150);          // espera a pessoa terminar de digitar o número
  }
  vezes.addEventListener('input', atualizarLogo);
  periodo.addEventListener('change', atualizar);
  atualizar();
})();
