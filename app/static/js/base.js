// Comportamentos de todas as telas: menu, busca global, tema, envio único, erro por campo, manter o digitado, dica do ?.
// (Antes ficava dentro de app/templates/base.html; foi para um arquivo próprio na Fase 6.)
(function(){
  var btn = document.getElementById('sidebar-toggle');
  var sidebar = document.getElementById('sidebar');
  if(!btn || !sidebar) return;
  // com o menu do celular aberto, a página de trás fica parada (style.css) e fora do alcance do Tab e do clique
  function prender(sim){ document.querySelectorAll('#conteudo, .pular-conteudo').forEach(function(e){ e.inert = sim; }); }
  btn.addEventListener('click', function(){
    var aberto = sidebar.classList.toggle('open');
    btn.setAttribute('aria-expanded', aberto ? 'true' : 'false');
    prender(aberto);
  });
  // Esc fecha o menu do celular e devolve o foco ao botão (sem isso só dava para fechar voltando ao botão e apertando Enter)
  document.addEventListener('keydown', function(ev){
    if(ev.key !== 'Escape' || !sidebar.classList.contains('open')) return;
    sidebar.classList.remove('open');
    btn.setAttribute('aria-expanded', 'false');
    prender(false);
    btn.focus();
  });
  // o tablet virou de lado (ou a janela cresceu) com o menu aberto: ele volta a ser a barra do lado, e a página é solta
  window.matchMedia('(min-width:901px)').addEventListener('change', function(ev){ if(ev.matches && sidebar.classList.contains('open')) btn.click(); });
})();

// busca global no topo da barra lateral — clientes, locações e equipamentos juntos,
// pra achar algo sem precisar saber antes em qual módulo está. As setas percorrem os achados, Enter abre o destacado (ou o primeiro) e Esc fecha
(function(){
  var input = document.getElementById('busca-global-input');
  var resultados = document.getElementById('busca-global-resultados');
  if(!input || !resultados) return;
  var aviso = document.getElementById('busca-global-aviso');      // só o leitor de tela lê: quantos achou
  var timeout, ativo = -1;

  function opcoes(){ return resultados.querySelectorAll('.sidebar-busca-item'); }

  function fechar(){
    resultados.style.display = 'none'; resultados.innerHTML = ''; aviso.textContent = '';
    ativo = -1;
    input.setAttribute('aria-expanded', 'false');
    input.removeAttribute('aria-activedescendant');
  }

  function destacar(indice){
    var todas = opcoes();
    if(!todas.length) return;
    ativo = (indice + todas.length) % todas.length;
    todas.forEach(function(o, i){ o.setAttribute('aria-selected', i === ativo ? 'true' : 'false'); });
    input.setAttribute('aria-activedescendant', todas[ativo].id);
    todas[ativo].scrollIntoView({block: 'nearest'});
  }

  input.addEventListener('input', function(){
    clearTimeout(timeout);
    var termo = input.value.trim();
    if(termo.length < 2){ fechar(); return; }
    timeout = setTimeout(function(){
      fetch('/busca-global.json?q=' + encodeURIComponent(termo)).then(function(r){ return r.json(); }).then(function(dados){
        if(input.value.trim() !== termo) return;                  // a pessoa já digitou outra coisa (ou limpou): esta resposta chegou tarde
        fechar();
        if(!dados.length){
          resultados.innerHTML = '<div class="sidebar-busca-vazio">Nada encontrado.</div>';
          resultados.style.display = 'block';
          aviso.textContent = 'Nada encontrado.';
          return;
        }
        dados.forEach(function(item, n){
          var a = document.createElement('a');
          a.className = 'sidebar-busca-item';
          a.href = item.url;
          a.id = 'busca-global-' + n;
          a.tabIndex = -1;                                        // quem anda pelos achados são as setas; o Tab segue para o menu
          a.setAttribute('role', 'option');
          a.setAttribute('aria-selected', 'false');
          var tipo = document.createElement('div');
          tipo.className = 'sidebar-busca-tipo';
          tipo.textContent = item.tipo;
          var titulo = document.createElement('div');
          titulo.className = 'sidebar-busca-titulo';
          if(item.tipo === 'Contrato' && item.titulo !== '—'){           // o número do contrato vai na plaqueta, como nas listas
            var numero = document.createElement('span');
            numero.className = 'plaqueta';
            numero.textContent = item.titulo;
            titulo.appendChild(numero);
          } else {
            titulo.textContent = item.titulo;
          }
          a.appendChild(tipo);
          a.appendChild(titulo);
          if(item.subtitulo){
            var sub = document.createElement('div');
            sub.className = 'sidebar-busca-sub';
            sub.textContent = item.subtitulo;
            a.appendChild(sub);
          }
          resultados.appendChild(a);
        });
        resultados.style.display = 'block';
        input.setAttribute('aria-expanded', 'true');
        aviso.textContent = dados.length + (dados.length === 1 ? ' resultado' : ' resultados') + '. Use as setas para escolher.';
      });
    }, 250);
  });

  input.addEventListener('keydown', function(ev){
    if(ev.key === 'Escape'){ input.value = ''; fechar(); input.blur(); }
    if(ev.key === 'Tab') fechar();
    if((ev.key === 'ArrowDown' || ev.key === 'ArrowUp') && opcoes().length){
      ev.preventDefault();
      destacar(ev.key === 'ArrowDown' ? ativo + 1 : Math.max(ativo, 0) - 1);
    }
    if(ev.key === 'Enter'){
      var escolhido = opcoes()[Math.max(ativo, 0)];
      if(escolhido){ ev.preventDefault(); window.location.href = escolhido.href; }
    }
  });

  document.addEventListener('click', function(ev){
    if(ev.target !== input && !resultados.contains(ev.target)) fechar();
  });
})();

// alterna entre tema claro e escuro, lembrando a escolha neste computador/navegador
(function(){
  var btn = document.getElementById('theme-toggle');
  if(!btn) return;
  btn.addEventListener('click', function(){
    var escuro = document.documentElement.getAttribute('data-theme') === 'dark';
    if(escuro){
      document.documentElement.removeAttribute('data-theme');
      try { localStorage.setItem('tema_locacao', 'light'); } catch(e) {}
    } else {
      document.documentElement.setAttribute('data-theme', 'dark');
      try { localStorage.setItem('tema_locacao', 'dark'); } catch(e) {}
    }
  });
})();

// feedback visual em qualquer formulário POST do sistema: desabilita o botão e mostra
// "Salvando..." — evita clique duplo (ex.: cadastrar o mesmo item 2 vezes) e deixa claro
// que a ação foi recebida, sem precisar mudar nada em cada tela
(function(){
  // código único de envio: cada formulário que grava leva um campo oculto "envio_id" novo a cada vez que a página é mostrada. Se o mesmo
  // envio chegar duas vezes ao servidor (clique duplo, Enter duplo, rede lenta), ele não grava outra vez e devolve o resultado do primeiro.
  // Formulário de arquivo e o de login ficam de fora.
  function novoCodigo(){
    if(window.crypto && crypto.randomUUID) return crypto.randomUUID().replace(/-/g, '');
    var bytes = new Uint8Array(16), hex = '';
    if(window.crypto && crypto.getRandomValues) crypto.getRandomValues(bytes);
    else for(var i = 0; i < 16; i++) bytes[i] = Math.floor(Math.random() * 256);
    for(var j = 0; j < 16; j++) hex += ('0' + bytes[j].toString(16)).slice(-2);
    return hex;
  }
  function marcarEnvios(refazer){
    document.querySelectorAll('form[method="post" i]').forEach(function(f){
      if((f.getAttribute('enctype') || '').toLowerCase() === 'multipart/form-data' || f.getAttribute('action') === '/login') return;
      var campo = f.querySelector('input[type="hidden"][name="envio_id"]');
      if(!campo){
        campo = document.createElement('input');
        campo.type = 'hidden';
        campo.name = 'envio_id';
        f.appendChild(campo);
      }
      if(refazer || !campo.value) campo.value = novoCodigo();
    });
  }
  marcarEnvios(false);
  // voltou pelo histórico (a página inteira vem da memória): código novo, senão um envio feito depois de corrigir algo seria visto como repetido
  window.addEventListener('pageshow', function(e){ if(e.persisted) marcarEnvios(true); });

  function restaurar(btn){
    btn.disabled = false;
    btn.removeAttribute('aria-busy');
    btn.style.minWidth = btn.style.maxWidth = btn.style.height = '';
    btn.textContent = btn.dataset.textoOriginal;
    delete btn.dataset.textoOriginal;
    // campo oculto que substituiu o nome/valor do botão enquanto ele ficou desabilitado
    // (um botão desabilitado não entra no envio do formulário) — remove se sobrou
    if(btn.name && btn.form){
      var oculto = btn.form.querySelector('input[type="hidden"][data-substituto-de="' + btn.name + '"]');
      if(oculto) oculto.remove();
    }
  }

  document.addEventListener('submit', function(ev){
    // a própria página já bloqueou o envio (validação do navegador, ou um confirm()
    // cancelado) — se o envio não vai mesmo acontecer, o botão não deve travar
    if(ev.defaultPrevented) return;
    var form = ev.target;
    if(!(form instanceof HTMLFormElement)) return;
    if(form.method.toLowerCase() !== 'post'){ marcarBusca(form, ev.submitter); return; }  // só formulários que gravam algo travam; busca e filtro (GET) só mostram o giro
    var btn = ev.submitter || form.querySelector('button[type="submit"]');
    // o botão já está travado ("Salvando..."): o envio anterior ainda está em andamento, então este segundo (Enter duplo, por exemplo) é barrado
    if(btn && btn.tagName === 'BUTTON' && btn.disabled){ ev.preventDefault(); return; }
    if(!btn || btn.tagName !== 'BUTTON') return;
    if(btn.name){
      var oculto = document.createElement('input');
      oculto.type = 'hidden';
      oculto.name = btn.name;
      oculto.value = btn.value;
      oculto.dataset.substitutoDe = btn.name;
      form.appendChild(oculto);
    }
    btn.dataset.textoOriginal = btn.textContent;
    // o botão fica do tamanho que tinha (UI-01, 22/12/2026): o texto muda para o leitor de tela e quem enxerga vê o giro no lugar dele (style.css, .btn[aria-busy]), sem empurrar os vizinhos
    var medida = getComputedStyle(btn);
    btn.style.minWidth = btn.style.maxWidth = medida.width;      // (e não width: o .u-fit manda nela com !important)
    btn.style.height = medida.height;
    btn.setAttribute('aria-busy', 'true');
    btn.disabled = true;
    btn.textContent = 'Salvando...';
    setTimeout(function(){ if(btn.disabled) restaurar(btn); }, 8000);
  });

  // busca e filtro: o botão mostra o giro enquanto a lista carrega, mas continua valendo (não trava e não muda de texto: pedir a mesma busca duas vezes não grava nada)
  function marcarBusca(form, botao){
    var btn = botao || form.querySelector('button[type="submit"]');
    if(!btn || btn.tagName !== 'BUTTON') return;
    btn.setAttribute('aria-busy', 'true');
    setTimeout(function(){ if(!btn.disabled) btn.removeAttribute('aria-busy'); }, 8000);
  }
  window.marcarBusca = marcarBusca;

  // volta pelo histórico do navegador (bfcache) com a mesma página ainda em memória:
  // o botão pode continuar travado do envio anterior — destrava de novo
  window.addEventListener('pageshow', function(){
    document.querySelectorAll('button[disabled][data-texto-original]').forEach(restaurar);
    document.querySelectorAll('button[aria-busy]').forEach(function(btn){ btn.removeAttribute('aria-busy'); });
  });
})();

// erro por campo: quando o navegador barra o envio por causa de um campo (obrigatório vazio,
// valor abaixo do mínimo...), mostra a mensagem em português logo abaixo dele — em vez do balão
// nativo, que aparece na língua do navegador e some sozinho. NÃO muda validação nenhuma (as
// regras continuam sendo as dos atributos do HTML); erro que vem do servidor continua na faixa
// do topo. Só age em campos que o navegador já marcou como inválidos.
(function(){
  var erros = new WeakMap();  // campo -> elemento da mensagem
  var contador = 0;
  var focoPendente = false;

  function eCampo(el){
    return !!el && /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName) && el.type !== 'hidden';
  }

  function formatar(el, v){
    var t = el.type, m;
    if(t === 'number' || t === 'range') return String(v).replace('.', ',');
    if(t === 'date' && (m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(v))) return m[3] + '/' + m[2] + '/' + m[1];
    if(t === 'datetime-local' && (m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}:\d{2})/.exec(v))) return m[3] + '/' + m[2] + '/' + m[1] + ' ' + m[4];
    if(t === 'month' && (m = /^(\d{4})-(\d{2})$/.exec(v))) return m[2] + '/' + m[1];
    return v;
  }

  function oQue(el){
    var t = el.type;
    if(t === 'date' || t === 'month') return 'uma data';
    if(t === 'datetime-local') return 'uma data e hora';
    if(t === 'time') return 'um horário';
    return '';
  }

  // texto de cada tipo de erro em português simples (o validationMessage do navegador vem na
  // língua do navegador e varia de um para outro); erro "customizado" já vem escrito pela página
  function mensagem(el){
    var v = el.validity, t = el.type, q = oQue(el);
    if(v.customError) return el.validationMessage;
    if(v.valueMissing){
      if(t === 'checkbox') return 'Marque esta caixinha para continuar.';
      if(el.tagName === 'SELECT') return 'Escolha uma opção da lista.';
      if(t === 'file') return 'Escolha um arquivo.';
      return 'Preencha este campo.';
    }
    if(v.typeMismatch) return t === 'email' ? 'Digite um e-mail válido, como nome@empresa.com.' : 'Digite um valor válido.';
    if(v.patternMismatch) return el.title ? 'Use o formato pedido: ' + el.title : 'Use o formato pedido para este campo.';
    if(v.tooShort) return 'Digite pelo menos ' + el.minLength + ' caracteres (agora tem ' + el.value.length + ').';
    if(v.tooLong) return 'Use no máximo ' + el.maxLength + ' caracteres.';
    if(v.badInput) return 'Esse valor não é válido. Confira o que foi digitado.';
    if(v.rangeUnderflow) return q ? 'Escolha ' + q + ' a partir de ' + formatar(el, el.min) + '.' : 'O valor mínimo é ' + formatar(el, el.min) + '.';
    if(v.rangeOverflow) return q ? 'Escolha ' + q + ' até ' + formatar(el, el.max) + '.' : 'O valor máximo é ' + formatar(el, el.max) + '.';
    if(v.stepMismatch){
      if(t !== 'number' && t !== 'range') return 'Esse valor não é permitido aqui.';
      var passo = parseFloat(el.step) || 1;
      if(passo % 1 === 0) return passo > 1 ? 'Digite um número inteiro, múltiplo de ' + passo + '.' : 'Digite um número inteiro.';
      var casas = (String(el.step).split('.')[1] || '').length;
      return 'Use no máximo ' + casas + (casas === 1 ? ' casa decimal.' : ' casas decimais.');
    }
    return el.validationMessage || 'Confira este campo.';
  }

  // onde a mensagem entra: logo depois do campo (ou da caixinha com o texto dela). Se o campo
  // está numa linha lateral (flex em linha), ela entra depois da linha inteira — no meio da linha
  // ela viraria mais um item e desmontaria o layout.
  function ancora(el){
    var a = el;
    if(el.type === 'checkbox' || el.type === 'radio') a = el.closest('label, .checkbox-row') || el;
    var pai = a.parentElement;
    if(pai){
      var cs = getComputedStyle(pai), emLinha = false;
      if(cs.display === 'flex' || cs.display === 'inline-flex') emLinha = cs.flexDirection.indexOf('column') !== 0;
      else if(cs.display === 'grid' || cs.display === 'inline-grid') emLinha = cs.gridTemplateColumns.split(' ').length > 1;
      if(emLinha) a = pai;
    }
    return a;
  }

  function ids(el){ return (el.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean); }

  function mostrar(el){
    var msg = erros.get(el);
    if(!msg){
      msg = document.createElement('div');
      msg.className = 'campo-erro';
      msg.id = 'erro-campo-' + (++contador);
      msg.setAttribute('role', 'alert');
      ancora(el).insertAdjacentElement('afterend', msg);
      erros.set(el, msg);
      el.setAttribute('aria-describedby', ids(el).concat(msg.id).join(' '));
    }
    el.setAttribute('aria-invalid', 'true');
    msg.textContent = mensagem(el);
  }

  function limpar(el){
    var msg = erros.get(el);
    if(!msg) return;
    var restantes = ids(el).filter(function(id){ return id !== msg.id; });
    if(restantes.length) el.setAttribute('aria-describedby', restantes.join(' '));
    else el.removeAttribute('aria-describedby');
    el.removeAttribute('aria-invalid');
    msg.remove();
    erros.delete(el);
  }
  window.limparErroDoCampo = limpar;      // para quem troca um campo por outro (patrimonio.js): o aviso sai junto com o campo antigo

  // o evento "invalid" não borbulha: por isso o ouvinte fica na fase de captura do document.
  // Cancelar o evento tira o balão nativo (e também o foco automático) — então o primeiro campo
  // inválido recebe o foco aqui mesmo.
  document.addEventListener('invalid', function(ev){
    var el = ev.target;
    if(!eCampo(el)) return;
    ev.preventDefault();
    mostrar(el);
    if(!focoPendente){
      focoPendente = true;
      setTimeout(function(){ focoPendente = false; }, 0);
      el.focus();
    }
  }, true);

  // enquanto a pessoa corrige, a mensagem some quando o valor fica certo (ou muda de texto
  // se o problema mudar) — só em campos que já estavam marcados
  function atualizar(ev){
    var el = ev.target;
    if(!eCampo(el) || !erros.has(el)) return;
    if(el.validity.valid) limpar(el); else mostrar(el);
  }
  document.addEventListener('input', atualizar);
  document.addEventListener('change', atualizar);

  // ao sair de um campo que o navegador já considera inválido (:user-invalid, o mesmo estado que
  // pinta a borda de vermelho), a mensagem aparece junto — sem isso a borda ficaria vermelha
  // sem dizer o motivo. Com o mouse apertado ela espera ele soltar: aparecendo antes, empurrava para
  // baixo o que estava sendo clicado (o nome na lista de clientes) e o clique se perdia
  var mouseApertado = false;
  document.addEventListener('mousedown', function(){ mouseApertado = true; }, true);
  document.addEventListener('mouseup', function(){ mouseApertado = false; }, true);
  document.addEventListener('focusout', function(ev){
    var el = ev.target;
    if(!eCampo(el)) return;
    function conferir(){
      setTimeout(function(){
        if(el.validity.valid){ limpar(el); return; }
        try { if(el.matches(':user-invalid')) mostrar(el); } catch(e) {}
      }, 0);
    }
    if(mouseApertado) document.addEventListener('mouseup', conferir, {capture: true, once: true});
    else conferir();
  });
})();

// manter o que foi digitado: se o envio de um formulário for RECUSADO pelo servidor (a página
// volta com uma faixa vermelha de erro), os campos voltam preenchidos como estavam, em vez de
// vazios. Nada disso grava algo incompleto: o registro só existe quando o servidor aceita.
// Só devolve logo depois de uma recusa — depois de um envio aceito o guardado é descartado, então
// um formulário nunca reaparece preenchido com dados de um lançamento que já foi salvo.
// Páginas com linhas dinâmicas (itens do contrato) escutam "locacao:preparar-restauracao"
// para criar as linhas que faltarem, e "locacao:restaurado" para refazer as contas.
(function(){
  var CHAVE = 'locacao_ultimo_envio';
  var VALIDADE_MS = 5 * 60 * 1000;
  var IGNORAR = /^(file|password|submit|button|image|reset)$/;

  function controlesDe(form, chave){
    return Array.prototype.filter.call(form.elements, function(el){
      return /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName) && (el.name || el.id) === chave;
    });
  }

  // ao enviar: guarda o que está preenchido (nome do campo + posição, para as linhas repetidas)
  document.addEventListener('submit', function(ev){
    if(ev.defaultPrevented) return;
    var form = ev.target;
    if(!(form instanceof HTMLFormElement) || form.method.toLowerCase() !== 'post') return;
    var campos = [], vistos = {};
    Array.prototype.forEach.call(form.elements, function(el){
      if(!/^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName) || el.disabled || IGNORAR.test(el.type)) return;
      var chave = el.name || el.id;
      if(!chave) return;
      vistos[chave] = (chave in vistos) ? vistos[chave] + 1 : 0;
      campos.push({k: chave, i: vistos[chave], v: el.value, c: (el.type === 'checkbox' || el.type === 'radio') ? el.checked : null});
    });
    try {
      sessionStorage.setItem(CHAVE, JSON.stringify({
        pagina: location.pathname, action: form.getAttribute('action') || '', quando: Date.now(), campos: campos
      }));
    } catch(e) {}
  });

  function aplicar(el, campo){
    if(el.type === 'checkbox' || el.type === 'radio'){
      el.checked = !!campo.c;
    } else if(el.type === 'hidden'){
      if(el.value !== '') return;  // já veio preenchido do servidor: vale o do servidor
      el.value = campo.v;
      return;
    } else {
      el.value = campo.v;
    }
    // avisa a página (contas, listas que dependem deste campo) — exceto onde ela pediu para não
    // avisar (a busca de cliente trata "input" como "a pessoa está digitando outro nome")
    if(el.dataset.restaurar === 'sem-eventos') return;
    el.dispatchEvent(new Event('input', {bubbles: true}));
    el.dispatchEvent(new Event('change', {bubbles: true}));
  }

  function restaurar(){
    var bruto = null;
    try { bruto = sessionStorage.getItem(CHAVE); sessionStorage.removeItem(CHAVE); } catch(e) { return; }
    if(!bruto) return;
    var guardado;
    try { guardado = JSON.parse(bruto); } catch(e) { return; }
    if(Date.now() - guardado.quando > VALIDADE_MS) return;
    if(!document.querySelector('.flash.danger')) return;   // só depois de uma recusa do servidor
    if(guardado.pagina !== location.pathname) return;      // e na mesma tela onde foi enviado
    try {
      if(!document.referrer || new URL(document.referrer).pathname !== guardado.pagina) return;
    } catch(e) { return; }
    var form = Array.prototype.find.call(document.forms, function(f){
      return f.method.toLowerCase() === 'post' && (f.getAttribute('action') || '') === guardado.action;
    });
    if(!form) return;

    var contagens = {};
    guardado.campos.forEach(function(c){ contagens[c.k] = Math.max(contagens[c.k] || 0, c.i + 1); });
    form.dispatchEvent(new CustomEvent('locacao:preparar-restauracao', {detail: {contagens: contagens}}));
    // um campo por vez, na ordem da tela, procurando de novo a cada um: escolher um equipamento
    // refaz o campo de patrimônio da linha, então o patrimônio guardado tem que vir depois dele
    guardado.campos.forEach(function(campo){
      var alvo = controlesDe(form, campo.k)[campo.i];
      if(alvo) aplicar(alvo, campo);
    });
    form.dispatchEvent(new CustomEvent('locacao:restaurado'));
    // formulário recolhido (Ajustar à mão, Renovar): abre, senão a pessoa lê a recusa e não acha o que corrigir
    var recolhido = form.closest('details');
    if(recolhido) recolhido.open = true;
  }
  restaurar();
})();

// Dica do "?" (.ajuda): ela abre embaixo do ícone; se por causa da posição do ícone (coluna da direita, celular)
// ela passaria da borda da tela, é empurrada para dentro dela. Sem JavaScript continua abrindo embaixo do ícone.
(function(){
  var FOLGA = 8;
  function encaixar(el){
    var ajuda = el && el.closest ? el.closest('.ajuda') : null;
    if(!ajuda) return;
    var dica = ajuda.querySelector('.ajuda-texto');
    if(!dica) return;
    dica.style.left = '';                                   // volta ao lugar de origem antes de medir
    var display = dica.style.display, visibilidade = dica.style.visibility;
    dica.style.display = 'block'; dica.style.visibility = 'hidden';   // mede sem piscar na tela
    var r = dica.getBoundingClientRect();
    var largura = document.documentElement.clientWidth, dx = 0;
    if(r.right > largura - FOLGA) dx = (largura - FOLGA) - r.right;
    if(r.left + dx < FOLGA) dx = FOLGA - r.left;
    dica.style.display = display; dica.style.visibility = visibilidade;
    if(dx) dica.style.left = dx + 'px';
  }
  document.addEventListener('mouseover', function(ev){ encaixar(ev.target); });
  document.addEventListener('focusin', function(ev){ encaixar(ev.target); });
  // Esc fecha a dica aberta sem tirar o mouse nem o foco do lugar; ela volta quando o mouse sai e entra de novo, ou o foco sai e volta
  document.addEventListener('keydown', function(ev){
    if(ev.key !== 'Escape') return;
    var abertas = Array.prototype.slice.call(document.querySelectorAll('.ajuda:hover, .ajuda:focus, .ajuda:focus-within'));
    var comFoco = document.activeElement && document.activeElement.closest ? document.activeElement.closest('.ajuda') : null;
    if(comFoco && abertas.indexOf(comFoco) < 0) abertas.push(comFoco);
    abertas.forEach(function(a){ a.classList.add('ajuda-fechada'); });
  });
  document.addEventListener('mouseout', function(ev){
    var a = ev.target.closest ? ev.target.closest('.ajuda') : null;
    if(a && !(ev.relatedTarget && a.contains(ev.relatedTarget))) a.classList.remove('ajuda-fechada');
  });
  document.addEventListener('focusout', function(ev){
    var a = ev.target.closest ? ev.target.closest('.ajuda') : null;
    if(a) a.classList.remove('ajuda-fechada');
  });
})();

// Depois de "Sair", o botão Voltar do navegador mostra a última tela guardada, com os dados (COD-06 da análise do frontend de 16/11/2026). O sistema NÃO manda "Cache-Control: no-store"
// (decisão do dono na auditoria de segurança de outubro: o Voltar tem de continuar como sempre, com o que foi digitado). Em vez disso, quando uma tela volta do histórico, este trecho a esconde
// na hora e pergunta ao servidor se a pessoa ainda está logada: se está, a tela reaparece do jeito que estava; se não está, a tela é recarregada e o servidor leva ao login.
(function(){
  if(location.pathname === '/login') return;
  var ESPERA_MAXIMA_MS = 3000;
  function voltouPeloHistorico(){
    try {
      var entrada = performance.getEntriesByType('navigation')[0];
      return !!entrada && entrada.type === 'back_forward';
    } catch(e) { return false; }
  }
  function conferirOLogin(){
    var raiz = document.documentElement, escondida = true, limite = null;
    function mostrar(){
      if(!escondida) return;
      escondida = false;
      clearTimeout(limite);
      raiz.style.visibility = '';
    }
    raiz.style.visibility = 'hidden';
    limite = setTimeout(mostrar, ESPERA_MAXIMA_MS);       // servidor sem resposta: a tela reaparece (o servidor continua exigindo o login em qualquer pedido)
    fetch('/relogio.json', {credentials: 'same-origin', cache: 'no-store', redirect: 'manual'}).then(function(r){
      var saiu = r.type === 'opaqueredirect' || r.redirected || r.status === 401 || r.status === 303;
      if(saiu){ clearTimeout(limite); location.reload(); return; }          // a tela fica escondida até o servidor mandar para o login
      mostrar();
    }).catch(mostrar);
  }
  window.addEventListener('pageshow', function(ev){ if(ev.persisted) conferirOLogin(); });      // a página inteira veio da memória (bfcache)
  if(voltouPeloHistorico()) conferirOLogin();                                                   // a página foi montada de novo a partir da cópia guardada
})();

// Texto colado maior que o campo (COD-08 da análise do frontend de 16/11/2026). O campo de texto agora tem `maxlength` (o mesmo limite que o servidor aplica ao gravar) e o navegador CORTA em
// silêncio o texto colado que passa dele; o sistema nunca corta texto sem avisar (README 9.1). Por isso, quando alguém cola mais do que cabe, o aviso aparece logo abaixo do campo, com quantos
// caracteres ficaram de fora; ele sai assim que a pessoa aperta uma tecla no campo (o evento "input" do próprio colar vem logo depois do aviso, então não serve para tirá-lo).
(function(){
  var avisos = new WeakMap();    // campo -> elemento do aviso
  function limiteDe(el){
    return el && /^(INPUT|TEXTAREA)$/.test(el.tagName) && el.maxLength > 0 ? el.maxLength : 0;
  }
  function tirar(el){
    var aviso = avisos.get(el);
    if(!aviso) return;
    aviso.remove();
    avisos.delete(el);
  }
  document.addEventListener('paste', function(ev){
    var el = ev.target, limite = limiteDe(el);
    if(!limite || !ev.clipboardData) return;
    var colado = ev.clipboardData.getData('text') || '';
    var substituido = Math.max(0, (el.selectionEnd || 0) - (el.selectionStart || 0));            // o trecho selecionado, que o colar troca
    var sobra = el.value.length - substituido + colado.length - limite;
    tirar(el);
    if(sobra <= 0) return;
    var aviso = document.createElement('div');
    aviso.className = 'campo-erro';
    aviso.setAttribute('role', 'status');
    aviso.textContent = 'O texto colado passa do limite deste campo (' + limite + ' caracteres): ' + sobra + (sobra === 1 ? ' caractere ficou' : ' caracteres ficaram') + ' de fora. Confira se falta alguma coisa.';
    el.insertAdjacentElement('afterend', aviso);
    avisos.set(el, aviso);
  }, true);
  document.addEventListener('keydown', function(ev){ tirar(ev.target); });
})();

// Rótulos: dentro de um .field o <label> e o campo que vem junto ficam ligados (for/id) aqui, para o leitor de tela anunciar o nome do campo e o clique no
// rótulo levar ao campo. Vale também para as linhas que a página cria depois (itens do contrato, acessórios, equipamento novo da remessa).
// Fica de fora o .field com mais de um campo (o endereço da obra, com um aria-label em cada) e o campo que já tem nome (aria-label, for, rótulo em volta).
(function(){
  var contador = 0;
  var CAMPOS = 'input:not([type="hidden"]):not([type="submit"]):not([type="button"]):not([type="reset"]):not([type="image"]), select, textarea';
  function ligarCampo(campo){
    var rotulos = Array.prototype.filter.call(campo.getElementsByTagName('label'), function(r){ return !r.querySelector(CAMPOS); });
    var controles = Array.prototype.filter.call(campo.querySelectorAll(CAMPOS), function(c){ return !c.closest('label') && !c.hidden; });
    if(controles.length !== 1 || !rotulos.length) return;
    var c = controles[0], r = rotulos[0];
    if(c.getAttribute('aria-label') || c.getAttribute('aria-labelledby')) return;
    if(r.getAttribute('for')) return;
    if(!c.id){ contador += 1; c.id = 'campo-auto-' + contador; }
    r.setAttribute('for', c.id);
  }
  function ligar(raiz){
    if(raiz.nodeType !== 1) return;
    if(raiz.classList && raiz.classList.contains('field')) ligarCampo(raiz);
    Array.prototype.forEach.call(raiz.querySelectorAll('.field'), ligarCampo);
  }
  ligar(document.body);
  if(window.MutationObserver){
    new MutationObserver(function(muts){
      muts.forEach(function(m){ Array.prototype.forEach.call(m.addedNodes, ligar); });
    }).observe(document.body, {childList: true, subtree: true});
  }
})();

// A janela de pergunta do próprio sistema (UI-03, 22/12/2026), no lugar da caixa cinza do navegador.
//   perguntar(texto, {titulo, acao, voltar, perigo})   promessa: true se a pessoa confirmou, false em Cancelar ou Esc
//   avisar(texto)                                       promessa: só um recado, com o botão Entendi
//   reenviar(form, botao)                               envia de novo o formulário que ficou esperando a resposta; quem pergunta no "submit" confere form.dataset.respondido para não perguntar outra vez
// A pergunta do texto (a primeira frase ou a última: "Excluir este telefone?", "... Salvar mesmo assim?") vira o título; o resto fica embaixo. Num navegador sem <dialog> vale o confirm() de sempre.
(function(){
  var janela, titulo, corpo, nao, sim, responder = null;

  function criar(tag, classe, id){
    var el = document.createElement(tag);
    el.className = classe;
    if(id) el.id = id;
    return el;
  }
  function montar(){
    janela = criar('dialog', 'janela');
    titulo = criar('h2', 'janela-titulo', 'janela-titulo');
    corpo = criar('p', 'janela-texto', 'janela-texto');
    nao = criar('button', 'btn btn-ghost');
    sim = criar('button', 'btn');
    nao.type = sim.type = 'button';
    nao.setAttribute('autofocus', '');                      // o cursor começa no botão que não faz nada
    nao.addEventListener('click', function(){ janela.close('nao'); });
    sim.addEventListener('click', function(){ janela.close('sim'); });
    janela.setAttribute('aria-labelledby', 'janela-titulo');
    janela.setAttribute('aria-describedby', 'janela-texto');
    janela.addEventListener('keydown', function(ev){ ev.stopPropagation(); });      // os atalhos da tela de trás (os da Fila, por exemplo) não valem enquanto a janela está aberta
    janela.addEventListener('close', function(){                                    // Cancelar, Esc e confirmar passam todos por aqui
      var r = responder;
      responder = null;
      if(r) r(janela.returnValue === 'sim');
    });
    var botoes = criar('div', 'janela-botoes');
    botoes.appendChild(nao);
    botoes.appendChild(sim);
    [titulo, corpo, botoes].forEach(function(el){ janela.appendChild(el); });
    document.body.appendChild(janela);
  }
  function separar(texto){
    var t = texto.trim(), pergunta = '';
    var inicio = t.match(/^((?:(?!\.\s)[^?])*\?)(?:\s+|$)/);
    if(inicio){ pergunta = inicio[1]; t = t.slice(inicio[0].length); }
    var fim = t.match(/^([\s\S]*[.)])\s+([^?]*\?)$/);
    if(fim){ pergunta = pergunta || fim[2]; t = fim[1]; }
    return {pergunta: pergunta, resto: t};
  }
  function abrir(texto, o, soAviso){
    if(!janela) montar();
    if(typeof janela.showModal !== 'function') return Promise.resolve(soAviso ? alert(texto) : confirm(texto));
    if(janela.open) return Promise.resolve(false);
    var p = separar(texto);
    titulo.textContent = o.titulo || p.pergunta || (soAviso ? 'Antes de continuar' : 'Confirma?');
    corpo.textContent = p.resto;
    corpo.hidden = !p.resto;
    var acao = o.acao || 'Confirmar';
    sim.hidden = soAviso;
    sim.textContent = acao;
    sim.className = 'btn ' + (o.perigo ? 'btn-danger' : 'btn-primary');
    nao.textContent = soAviso ? 'Entendi' : (o.voltar || (/^cancelar/i.test(acao) ? 'Voltar' : 'Cancelar'));      // "Cancelar a conta" ao lado de "Cancelar" confundiria
    janela.returnValue = '';
    janela.showModal();
    nao.focus();
    return new Promise(function(r){ responder = r; });
  }
  window.perguntar = function(texto, opcoes){ return abrir(texto, opcoes || {}, false); };
  window.avisar = function(texto){ return abrir(texto, {}, true); };
  window.reenviar = function(form, botao){
    form.dataset.respondido = '1';
    if(form.requestSubmit) form.requestSubmit(botao || null);
    else if(botao) botao.click();
    else form.submit();
    delete form.dataset.respondido;
  };
})();

// Comportamentos ligados por atributos, no lugar de onclick/onchange/onsubmit escritos dentro das telas: as telas não levam JavaScript dentro do HTML, o que também deixa o
// sistema pronto para a proteção CSP (o navegador só executa o que vem dos arquivos do próprio sistema).
//   data-envia-ao-mudar                   num campo de filtro: ao mudar o valor, envia o formulário dele
//   data-confirma="mensagem"              num formulário, ou no botão que o envia: pergunta antes de enviar ("Cancelar" não envia; confirmando, o formulário leva confirmado=1, que o servidor exige)
//   data-confirma-modelo="...{campo}..."  num formulário: igual, trocando {campo} pelo que está escrito no campo de mesmo nome
//   data-confirma-titulo="..."            (opcional) o título da janela, com o nome do registro; sem ele o título é a pergunta que está na mensagem
//   data-confirma-acao="..."              (opcional) o texto do botão que confirma ("Excluir contrato"); sem ele é o texto do botão que a pessoa clicou
(function(){
  document.addEventListener('change', function(ev){
    var campo = ev.target;
    if(campo && campo.hasAttribute && campo.hasAttribute('data-envia-ao-mudar') && campo.form){
      window.marcarBusca(campo.form);
      campo.form.submit();
    }
  });

  // na fase de captura, para a pergunta vir ANTES dos outros ouvintes de "submit" (o "Salvando..." e o "manter o digitado" só agem se o envio não foi cancelado)
  document.addEventListener('submit', function(ev){
    var form = ev.target;
    if(!(form instanceof HTMLFormElement)) return;
    if(form.dataset.respondido) return;                       // é o segundo envio, já com a resposta
    var botao = ev.submitter;
    var doBotao = botao ? botao.dataset : {};
    var mensagem = doBotao.confirma || form.dataset.confirma;
    if(!mensagem && form.dataset.confirmaModelo){
      mensagem = form.dataset.confirmaModelo.replace(/\{(\w+)\}/g, function(inteiro, nome){
        var campo = form.elements[nome];
        return campo ? campo.value : inteiro;
      });
    }
    if(!mensagem) return;
    // a janela não segura o navegador como o confirm(): este envio para aqui, sem ninguém mais ver, e só com o sim o formulário é enviado de novo pelo mesmo botão
    ev.preventDefault();
    ev.stopImmediatePropagation();
    perguntar(mensagem, {
      titulo: doBotao.confirmaTitulo || form.dataset.confirmaTitulo,
      acao: doBotao.confirmaAcao || form.dataset.confirmaAcao || (botao && botao.textContent.trim()),
      perigo: !!botao && botao.classList.contains('btn-danger')
    }).then(function(confirmou){
      if(!confirmou) return;
      marcarComoConfirmado(form);
      reenviar(form, botao);
    });
  }, true);

  // Depois do sim da janela, o formulário leva o campo `confirmado=1`: é ele que o servidor exige para apagar, cancelar ou desfazer (app/confirmacao.py, COD-05). Sem este script o
  // clique chega sem o campo e o servidor não faz nada; assim a pergunta não pode ser pulada por um defeito no navegador. Nas demais perguntas (inativar, ligar mesmo assim) o campo
  // vai também e é ignorado.
  function marcarComoConfirmado(form){
    var campo = form.querySelector('input[type="hidden"][name="confirmado"]');
    if(!campo){
      campo = document.createElement('input');
      campo.type = 'hidden';
      campo.name = 'confirmado';
      form.appendChild(campo);
    }
    campo.value = '1';
  }
})();

// A rodinha do mouse não muda o valor de um campo de número (DEF-08 da análise do frontend de 16/11/2026). No Edge e no Chrome, com o campo em foco e o mouse em cima dele, girar a
// rodinha soma ou tira um passo do valor: R$ 300,00 virou R$ 299,97 sem nenhum aviso (e uma quantidade de 10 virou 8 em dois giros), e a página não rolava. Aqui o campo perde o foco
// no primeiro giro: o valor fica como está e a página rola normalmente. As setas do teclado continuam mudando o valor. O ouvinte fica no document, na fase de captura (antes de o
// navegador somar o passo), então vale também para os campos que os scripts criam depois (linhas do Novo contrato e do Novo relatório); é passivo para não atrasar a rolagem.
(function(){
  document.addEventListener('wheel', function(ev){
    var campo = ev.target;
    if(campo && campo.tagName === 'INPUT' && campo.type === 'number' && campo === document.activeElement) campo.blur();
  }, {capture: true, passive: true});
})();

// Cursor pronto no primeiro campo de um cadastro novo (IDE-03 da análise do frontend de 16/11/2026). O primeiro campo de cada tela de "Novo" (cliente, fornecedor, equipamento, ordem de
// serviço e plano preventivo) leva data-foco-inicial, e aqui o cursor vai para ele assim que a tela abre, para começar a digitar sem clicar antes. Só quando o aparelho tem mouse (ponteiro
// fino e hover): no celular o teclado da tela abriria junto e cobriria mais da metade do formulário. Só o primeiro campo marcado recebe o foco, sem rolar a página; nada acontece se ele
// estiver desligado ou escondido, ou se outro campo já estiver com o foco. As telas de Editar não levam o atributo (os dados já vêm preenchidos).
(function(){
  var campo = document.querySelector('[data-foco-inicial]');
  if(!campo || campo.disabled || campo.hidden) return;
  if(!window.matchMedia || !window.matchMedia('(pointer: fine) and (hover: hover)').matches) return;
  var ativo = document.activeElement;
  if(ativo && ativo !== document.body && ativo !== campo) return;
  campo.focus({preventScroll: true});
})();
