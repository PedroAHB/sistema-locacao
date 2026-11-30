// Resumo de Locação (Documentos): a escolha dos contratos e dos relatórios, a busca dentro do cliente e a prévia do documento.
// - marcar um contrato marca os relatórios dele (dá para desmarcar um a um); desmarcar o contrato desmarca todos;
// - marcar um relatório marca também o contrato dele (o relatório não vive sozinho no documento);
// - "Marcar todos" marca o que está à mostra (com uma busca ligada, só o que ela deixou) e "Limpar" desmarca tudo, inclusive o que a busca escondeu; as duas mexem SÓ nas caixas de contrato, relatório
//   e relatório antigo, nunca na opção "Documento para o cliente"; a contagem diz o que está marcado e quantos marcados estão fora da busca; sem nada marcado o envio é barrado (o servidor confere de novo);
// - a busca "neste cliente" esconde as linhas que não combinam (todas as palavras, sem acento nem maiúscula, em número, datas, endereço, CEP, equipamentos, situação, valor e relatórios), sem ir ao
//   servidor; o que fica escondido continua marcado e entra no documento;
// - "Ver prévia" pede ao servidor o documento da escolha atual e mostra aqui, sem baixar nada; mexer na escolha depois avisa que a prévia ficou velha.
// O cascateio só responde a CLIQUE: quando o sistema devolve o que a pessoa tinha marcado depois de uma recusa (base.js dispara "change"), cada caixa volta como estava.
(function(){
  var form = document.getElementById('resumo-de-locacao');
  if(!form) return;
  var CAIXAS = 'input[data-contrato], input[data-do-contrato], input[data-antigo]';
  var contagem = document.getElementById('resumo-contagem');
  var erro = document.getElementById('resumo-erro');

  function caixas(seletor){ return Array.prototype.slice.call(form.querySelectorAll(seletor)); }
  function marcadas(seletor){ return caixas(seletor).filter(function(c){ return c.checked; }).length; }
  function plural(n, um, varios){ return n + ' ' + (n === 1 ? um : varios); }
  function escondida(caixa){ var linha = caixa.closest('tr'); return !!(linha && linha.hidden); }
  function nadaMarcado(){ return marcadas('input[data-contrato]') + marcadas('input[data-antigo]') === 0; }

  function atualizar(){
    var contratos = marcadas('input[data-contrato]');
    var relatorios = marcadas('input[data-do-contrato]');
    var antigos = marcadas('input[data-antigo]');
    var fora = caixas('input[data-contrato], input[data-antigo]').filter(function(c){ return c.checked && escondida(c); }).length;
    var partes = [];
    if(contratos) partes.push(plural(contratos, 'contrato', 'contratos'));
    if(relatorios) partes.push(plural(relatorios, 'relatório', 'relatórios'));
    if(antigos) partes.push(plural(antigos, 'relatório antigo', 'relatórios antigos'));
    contagem.textContent = partes.length ? partes.join(', ') + (contratos + relatorios + antigos === 1 ? ' marcado' : ' marcados') + (fora ? ' (' + plural(fora, 'está fora da busca atual', 'estão fora da busca atual') + ')' : '') + '.' : 'Nada marcado.';
    if(contratos || antigos) erro.hidden = true;
  }

  // ---- a busca dentro do cliente
  var campoBusca = document.getElementById('campo-filtro');
  var contagemBusca = document.getElementById('filtro-contagem');
  var semResultado = document.getElementById('filtro-vazio');
  var linhasDeContrato = Array.prototype.slice.call(form.querySelectorAll('tr.rl-contrato'));
  var linhasDeAntigo = Array.prototype.slice.call(form.querySelectorAll('#relatorios-antigos-do-resumo tbody tr'));
  var relatoriosDoContrato = {};
  Array.prototype.forEach.call(form.querySelectorAll('tr.rl-relatorio'), function(linha){
    var dono = linha.getAttribute('data-grupo');
    (relatoriosDoContrato[dono] = relatoriosDoContrato[dono] || []).push(linha);
  });

  function normalizar(texto){ return (texto || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, ''); }
  function combina(linha, palavras){
    var alvo = linha.getAttribute('data-busca') || '';
    return palavras.every(function(p){ return alvo.indexOf(p) !== -1; });
  }
  function esconderTabela(linhas, tudoEscondido){
    if(!linhas.length) return;
    var tabela = linhas[0].closest('.table-wrap');
    if(tabela) tabela.hidden = tudoEscondido;
    var titulo = tabela && tabela.previousElementSibling;
    if(titulo && titulo.classList.contains('rl-titulo')) titulo.hidden = tudoEscondido;
  }

  function filtrar(){
    if(!campoBusca) return;
    var palavras = normalizar(campoBusca.value).split(/\s+/).filter(Boolean);
    var contratosVisiveis = 0, antigosVisiveis = 0;
    linhasDeContrato.forEach(function(linha){
      var ok = combina(linha, palavras);
      linha.hidden = !ok;
      (relatoriosDoContrato[linha.getAttribute('data-grupo')] || []).forEach(function(r){ r.hidden = !ok; });
      if(ok) contratosVisiveis++;
    });
    linhasDeAntigo.forEach(function(linha){
      var ok = combina(linha, palavras);
      linha.hidden = !ok;
      if(ok) antigosVisiveis++;
    });
    esconderTabela(linhasDeContrato, linhasDeContrato.length > 0 && contratosVisiveis === 0);
    esconderTabela(linhasDeAntigo, linhasDeAntigo.length > 0 && antigosVisiveis === 0);
    var texto = '';
    if(palavras.length){
      if(linhasDeContrato.length) texto = 'Mostrando ' + contratosVisiveis + ' de ' + plural(linhasDeContrato.length, 'contrato', 'contratos');
      if(linhasDeAntigo.length) texto += (texto ? ' e ' : 'Mostrando ') + antigosVisiveis + ' de ' + plural(linhasDeAntigo.length, 'relatório antigo', 'relatórios antigos');
    }
    contagemBusca.textContent = texto;
    semResultado.hidden = !(palavras.length && contratosVisiveis + antigosVisiveis === 0);
    atualizar();
  }
  if(campoBusca){
    campoBusca.addEventListener('input', filtrar);
    campoBusca.addEventListener('keydown', function(e){
      if(e.key === 'Escape' && campoBusca.value){ campoBusca.value = ''; filtrar(); }
    });
  }

  // ---- a prévia do documento
  var painel = document.getElementById('resumo-previa');
  var corpoDaPrevia = document.getElementById('previa-corpo');
  var estadoDaPrevia = document.getElementById('previa-estado');
  var avisoDaPrevia = document.getElementById('previa-aviso');
  var erroDaPrevia = document.getElementById('previa-erro');
  var enderecoDaPrevia = form.getAttribute('data-previa');
  var pedidoDaPrevia = 0;

  function previaFicouVelha(){ if(painel && !painel.hidden) avisoDaPrevia.hidden = false; }

  function mostrarErroDaPrevia(texto){
    corpoDaPrevia.textContent = '';
    erroDaPrevia.textContent = texto;
    erroDaPrevia.hidden = false;
    estadoDaPrevia.textContent = '';
  }

  function mostrarPrevia(){
    if(!painel) return;
    if(nadaMarcado()){ erro.hidden = false; erro.scrollIntoView({block: 'nearest'}); return; }
    var primeira = painel.hidden;
    var meu = ++pedidoDaPrevia;
    painel.hidden = false;
    painel.setAttribute('aria-busy', 'true');
    avisoDaPrevia.hidden = true;
    erroDaPrevia.hidden = true;
    estadoDaPrevia.textContent = 'Montando a prévia…';
    if(primeira) painel.scrollIntoView({behavior: 'smooth', block: 'start'});
    fetch(enderecoDaPrevia, {method: 'POST', body: new URLSearchParams(new FormData(form)), credentials: 'same-origin'})
      .then(function(r){ return r.text().then(function(texto){ return {ok: r.ok, texto: texto}; }); })
      .then(function(r){
        if(meu !== pedidoDaPrevia) return;
        painel.removeAttribute('aria-busy');
        if(r.ok){
          // o HTML vem pronto e com todo texto escapado do servidor (app/documento_saidas.py); entra lido por DOMParser (que não executa nada), sem montar o HTML à mão em JavaScript
          var lido = new DOMParser().parseFromString(r.texto, 'text/html');
          corpoDaPrevia.textContent = '';
          Array.prototype.forEach.call(lido.body.childNodes, function(no){ corpoDaPrevia.appendChild(document.importNode(no, true)); });
          estadoDaPrevia.textContent = 'É assim que o documento sai.';
          return;
        }
        var mensagem = 'Não foi possível montar a prévia. Tente de novo.';
        try { mensagem = JSON.parse(r.texto).erro || mensagem; } catch(e) { /* resposta que não é JSON: fica a mensagem padrão */ }
        mostrarErroDaPrevia(mensagem);
      })
      .catch(function(){
        if(meu !== pedidoDaPrevia) return;
        painel.removeAttribute('aria-busy');
        mostrarErroDaPrevia('Não foi possível montar a prévia. Confira a conexão e tente de novo.');
      });
  }

  function fecharPrevia(){
    if(!painel) return;
    pedidoDaPrevia++;
    painel.hidden = true;
    corpoDaPrevia.textContent = '';
  }

  // ---- as caixas e os botões
  form.addEventListener('click', function(e){
    var caixa = e.target;
    if(!caixa || caixa.type !== 'checkbox') return;
    if(caixa.hasAttribute('data-contrato')){
      caixas('input[data-do-contrato="' + caixa.value + '"]').forEach(function(r){ r.checked = caixa.checked; });
    } else if(caixa.hasAttribute('data-do-contrato') && caixa.checked){
      var dono = form.querySelector('input[data-contrato][value="' + caixa.getAttribute('data-do-contrato') + '"]');
      if(dono) dono.checked = true;
    }
  });
  form.addEventListener('change', function(){ atualizar(); previaFicouVelha(); });

  form.addEventListener('click', function(e){
    var botao = e.target.closest ? e.target.closest('[data-resumo-acao]') : null;
    if(!botao) return;
    var acao = botao.getAttribute('data-resumo-acao');
    if(acao === 'previa' || acao === 'atualizar'){ mostrarPrevia(); return; }
    if(acao === 'fechar'){ fecharPrevia(); return; }
    var marcar = acao === 'todos';
    caixas(CAIXAS).forEach(function(c){ if(!marcar) c.checked = false; else if(!escondida(c)) c.checked = true; });
    atualizar();
    previaFicouVelha();
  });

  form.addEventListener('submit', function(e){
    if(nadaMarcado()){
      e.preventDefault();
      erro.hidden = false;
      erro.scrollIntoView({block: 'nearest'});
    }
  });
  atualizar();
})();
