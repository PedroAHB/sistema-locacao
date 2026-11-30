// Faixa de aviso: o relógio deste computador (do navegador) e o do servidor (onde o sistema roda) têm de estar quase iguais.
// As datas que a pessoa digita nos formulários saem do relógio deste computador; o aviso de "data que ainda não chegou", os atrasos, os vencimentos e a validade do login usam o do
// servidor. Se passar da tolerância que o servidor diz (GET /relogio.json), a faixa aparece em todas as telas. No próprio computador do servidor os dois relógios são o mesmo.
(function(){
  var faixa = document.getElementById('faixa-relogio');
  if(!faixa || !window.fetch) return;
  function duracao(milissegundos){
    var minutos = Math.round(milissegundos / 60000);
    if(minutos < 60) return minutos + (minutos === 1 ? ' minuto' : ' minutos');
    var horas = Math.round(minutos / 60);
    if(horas < 48) return horas + (horas === 1 ? ' hora' : ' horas');
    var dias = Math.round(horas / 24);
    return dias + (dias === 1 ? ' dia' : ' dias');
  }
  var antes = Date.now();
  fetch(faixa.dataset.endereco, {cache: 'no-store', credentials: 'same-origin', headers: {'Accept': 'application/json'}})
    .then(function(r){ return r.ok ? r.json() : Promise.reject(); })
    .then(function(servidor){
      // o relógio do servidor foi lido em algum ponto entre o pedido e a resposta: compara com o meio do caminho
      var diferenca = servidor.agora - (antes + Date.now()) / 2;                // positivo: o servidor está à frente deste computador
      if(Math.abs(diferenca) <= servidor.tolerancia_minutos * 60000) return;
      faixa.textContent = 'Atenção: o relógio do servidor (o computador onde o sistema roda) está ' + duracao(Math.abs(diferenca)) + (diferenca > 0 ? ' à frente' : ' atrás') +
        ' do relógio deste computador. Um dos dois está com a data ou a hora erradas: confira a data e a hora do Windows nos dois. As datas que você digita saem do relógio deste ' +
        'computador; as conferências do sistema (data que ainda não chegou, atrasos, vencimentos) usam o do servidor.';
      faixa.hidden = false;
    })
    .catch(function(){ /* sem resposta: não dá para comparar, e um aviso que não se sabe se é verdade é pior que nenhum */ });
})();
