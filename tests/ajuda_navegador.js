// "Navegador de mentira" para os testes dos scripts das telas (COD-04 da análise do frontend de 16/11/2026). Não é um teste: roda no Node, chamado por tests/ajuda_navegador.py.
//
// Faz de conta que é um navegador, só com o que os scripts de app/static/js/ usam: lê o HTML de uma tela já montada (as peças e os dados que o servidor mandou), roda os .js que ela carrega
// e deixa o teste CLICAR, DIGITAR, ESCOLHER e APERTAR TECLAS; o que o script faz (muda a tela, pede ao servidor, envia o formulário, abre a janela de confirmação) fica registrado para o
// teste conferir. Não é um navegador de verdade: não desenha nada (medidas de tela são as que o teste dá), não valida tudo o que o navegador valida (só campo obrigatório, mínimo e máximo
// de número e campo marcado como inválido pelo script) e o tempo é virtual (`avancar(ms)` roda os temporizadores). A conferência com o navegador de verdade fica à parte.
//
// Uso (dentro do cenário do teste): nav.window, nav.document, nav.clicar(el), nav.digitar(el, texto), nav.escolher(select, valor), nav.tecla(el, 'Escape'), nav.enviar(form),
// await nav.avancar(250), await nav.aguardar(); o que aconteceu: nav.envios, nav.navegacoes, nav.confirmacoes, nav.alertas, nav.pedidos (fetch), nav.erros (erros dos scripts).
'use strict';
const vm = require('vm');
const fs = require('fs');
const path = require('path');
const nodeCrypto = require('crypto');

const VAZIAS = new Set(['area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr', 'param']);
const TEXTO_CRU = new Set(['script', 'style']);
const TEXTO_COM_ENTIDADES = new Set(['textarea', 'title']);
const FECHA_SOZINHA = new Set(['option', 'li', 'p', 'dt', 'dd']);

function decodificar(t) {
  return t.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, function (m, e) {
    if (e[0] === '#') return String.fromCodePoint(e[1].toLowerCase() === 'x' ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10));
    const mapa = {amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ', ndash: '–', mdash: '—', hellip: '…', middot: '·', times: '×', rarr: '→', larr: '←'};
    return e in mapa ? mapa[e] : m;
  });
}
function escapar(t) { return String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); }
function escaparAtributo(t) { return String(t).replace(/&/g, '&amp;').replace(/"/g, '&quot;'); }
const kebab = (s) => s.replace(/[A-Z]/g, (c) => '-' + c.toLowerCase());
const camel = (s) => s.replace(/-([a-z])/g, (m, c) => c.toUpperCase());

// ---------------------------------------------------------------------------------------------------------------- eventos
class AlvoDeEventos {
  constructor() { this._ouvintes = []; }
  addEventListener(tipo, fn, opcoes) {
    const captura = typeof opcoes === 'boolean' ? opcoes : !!(opcoes && opcoes.capture);
    const uma = !!(opcoes && typeof opcoes === 'object' && opcoes.once);
    if (this._ouvintes.some((l) => l.tipo === tipo && l.fn === fn && l.captura === captura)) return;
    this._ouvintes.push({tipo, fn, captura, uma});
  }
  removeEventListener(tipo, fn, opcoes) {
    const captura = typeof opcoes === 'boolean' ? opcoes : !!(opcoes && opcoes.capture);
    this._ouvintes = this._ouvintes.filter((l) => !(l.tipo === tipo && l.fn === fn && l.captura === captura));
  }
  dispatchEvent(ev) { return despachar(this, ev); }
}

class Evento {
  constructor(tipo, opcoes) {
    opcoes = opcoes || {};
    this.type = tipo; this.bubbles = !!opcoes.bubbles; this.cancelable = !!opcoes.cancelable; this.defaultPrevented = false;
    this.target = null; this.currentTarget = null; this._parou = false; this._parouJa = false; this.detail = opcoes.detail === undefined ? null : opcoes.detail;
    Object.keys(opcoes).forEach((k) => { if (!(k in this)) this[k] = opcoes[k]; });
  }
  preventDefault() { if (this.cancelable) this.defaultPrevented = true; }
  stopPropagation() { this._parou = true; }
  stopImmediatePropagation() { this._parou = true; this._parouJa = true; }
}

function despachar(alvo, ev) {
  const nav = alvo._nav || (alvo.ownerDocument && alvo.ownerDocument._nav);
  ev.target = alvo;
  const caminho = [];
  for (let x = alvo; x; x = x.parentNode) caminho.push(x);
  if (caminho[caminho.length - 1] && caminho[caminho.length - 1].nodeType === 9) caminho.push(caminho[caminho.length - 1].defaultView);
  const chamar = function (no, fase) {
    ev.currentTarget = no;
    const lista = (no._ouvintes || []).filter((l) => l.tipo === ev.type && (fase === 'captura' ? l.captura : fase === 'bolha' ? !l.captura : true));
    for (const l of lista) {
      if (l.uma) no.removeEventListener(ev.type, l.fn, l.captura);
      try { l.fn.call(no, ev); } catch (erro) { if (nav) nav.erros.push(`${ev.type}: ${erro && erro.stack ? erro.stack.split('\n').slice(0, 3).join(' | ') : erro}`); }
      if (ev._parouJa) break;
    }
  };
  for (let i = caminho.length - 1; i > 0 && !ev._parou; i--) chamar(caminho[i], 'captura');
  if (!ev._parou) chamar(alvo, 'alvo');
  if (ev.bubbles) for (let i = 1; i < caminho.length && !ev._parou; i++) chamar(caminho[i], 'bolha');
  ev.currentTarget = null;
  return !ev.defaultPrevented;
}

// ---------------------------------------------------------------------------------------------------------------- seletores
function lerCompostos(seletor) {
  const partes = []; let i = 0; const s = seletor.trim();
  let combinador = ' ';
  while (i < s.length) {
    while (s[i] === ' ') i++;
    if (s[i] === '>' || s[i] === '+' || s[i] === '~') { combinador = s[i]; i++; continue; }
    const composto = {tag: null, id: null, classes: [], attrs: [], pseudos: [], combinador};
    let achou = false;
    while (i < s.length && s[i] !== ' ' && s[i] !== '>' && s[i] !== '+' && s[i] !== '~') {
      let m;
      const resto = s.slice(i);
      if ((m = /^(\*|[a-zA-Z][\w-]*)/.exec(resto)) && !achou) { composto.tag = m[1] === '*' ? null : m[1].toLowerCase(); i += m[0].length; }
      else if ((m = /^#([\w-]+)/.exec(resto))) { composto.id = m[1]; i += m[0].length; }
      else if ((m = /^\.([\w-]+)/.exec(resto))) { composto.classes.push(m[1]); i += m[0].length; }
      else if ((m = /^\[\s*([\w-]+)\s*(?:([~|^$*]?=)\s*(?:"([^"]*)"|'([^']*)'|([^\s\]]+))\s*(i)?)?\s*\]/.exec(resto))) {
        composto.attrs.push({nome: m[1].toLowerCase(), op: m[2] || null, valor: m[3] !== undefined ? m[3] : m[4] !== undefined ? m[4] : m[5], semCaixa: !!m[6]}); i += m[0].length;
      } else if ((m = /^:([\w-]+)/.exec(resto))) {
        i += m[0].length; let arg = null;
        if (s[i] === '(') { let n = 1, j = i + 1; while (j < s.length && n) { if (s[j] === '(') n++; if (s[j] === ')') n--; j++; } arg = s.slice(i + 1, j - 1); i = j; }
        composto.pseudos.push({nome: m[1], arg});
      } else throw new Error('seletor não suportado pelo navegador de mentira: ' + seletor);
      achou = true;
    }
    partes.push(composto); combinador = ' ';
  }
  return partes;
}
function dividirLista(s) {
  const saida = []; let nivel = 0, atual = '', aspas = null;
  for (const c of s) {
    if (aspas) { atual += c; if (c === aspas) aspas = null; continue; }
    if (c === '"' || c === "'") { aspas = c; atual += c; continue; }
    if (c === '(' || c === '[') nivel++;
    if (c === ')' || c === ']') nivel--;
    if (c === ',' && !nivel) { saida.push(atual); atual = ''; } else atual += c;
  }
  saida.push(atual);
  return saida.map((x) => x.trim()).filter(Boolean);
}
function casaComposto(el, c) {
  if (c.tag && el.tag !== c.tag) return false;
  if (c.id && el.getAttribute('id') !== c.id) return false;
  for (const k of c.classes) if (!el.classList.contains(k)) return false;
  for (const a of c.attrs) {
    const v = el.getAttribute(a.nome);
    if (v === null) return false;
    if (!a.op) continue;
    let x = v, y = a.valor;
    if (a.semCaixa) { x = x.toLowerCase(); y = y.toLowerCase(); }
    if (a.op === '=' && x !== y) return false;
    if (a.op === '^=' && !x.startsWith(y)) return false;
    if (a.op === '$=' && !x.endsWith(y)) return false;
    if (a.op === '*=' && !x.includes(y)) return false;
    if (a.op === '~=' && !x.split(/\s+/).includes(y)) return false;
  }
  for (const p of c.pseudos) {
    const doc = el.ownerDocument;
    if (p.nome === 'not') { if (dividirLista(p.arg).some((sel) => casaSeletor(el, sel))) return false; }
    else if (p.nome === 'checked') { if (!el.checked) return false; }
    else if (p.nome === 'disabled') { if (!el.disabled) return false; }
    else if (p.nome === 'enabled') { if (el.disabled) return false; }
    else if (p.nome === 'first-child') { if (!el.parentNode || el.parentNode.children[0] !== el) return false; }
    else if (p.nome === 'last-child') { if (!el.parentNode || el.parentNode.children[el.parentNode.children.length - 1] !== el) return false; }
    else if (p.nome === 'hover') { if (!el._hover && !(doc._mouseEm && el.contains(doc._mouseEm))) return false; }
    else if (p.nome === 'focus') { if (doc.activeElement !== el) return false; }
    else if (p.nome === 'focus-within') { if (!doc.activeElement || !el.contains(doc.activeElement)) return false; }
    else throw new Error('pseudo-classe não suportada pelo navegador de mentira: :' + p.nome);
  }
  return true;
}
function casaSeletor(el, seletor, raiz) {
  const partes = lerCompostos(seletor);
  const casar = function (no, idx) {
    if (!no || no.nodeType !== 1 || !casaComposto(no, partes[idx])) return false;
    if (idx === 0) return true;
    const comb = partes[idx].combinador;
    if (comb === '>') return casar(no.parentNode, idx - 1);
    if (comb === '+') return casar(no.previousElementSibling, idx - 1);
    for (let p = no.parentNode; p && p.nodeType === 1; p = p.parentNode) if (casar(p, idx - 1)) return true;
    return false;
  };
  return casar(el, partes.length - 1);
}
function consultar(raiz, seletor, todos) {
  const lista = dividirLista(seletor), achados = [];
  const andar = function (no) {
    for (const f of no.childNodes) {
      if (f.nodeType !== 1) continue;
      if (lista.some((sel) => casaSeletor(f, sel))) { achados.push(f); if (!todos) return true; }
      if (andar(f) && !todos) return true;
    }
    return false;
  };
  andar(raiz);
  return todos ? achados : (achados[0] || null);
}

// ---------------------------------------------------------------------------------------------------------------- nós
class No extends AlvoDeEventos {
  constructor(doc) { super(); this.ownerDocument = doc; this.parentNode = null; this.childNodes = []; }
  get _nav() { return this.ownerDocument && this.ownerDocument._nav; }
  get firstChild() { return this.childNodes[0] || null; }
  get lastChild() { return this.childNodes[this.childNodes.length - 1] || null; }
  get nextSibling() { if (!this.parentNode) return null; const l = this.parentNode.childNodes; return l[l.indexOf(this) + 1] || null; }
  get previousSibling() { if (!this.parentNode) return null; const l = this.parentNode.childNodes; return l[l.indexOf(this) - 1] || null; }
  get parentElement() { return this.parentNode && this.parentNode.nodeType === 1 ? this.parentNode : null; }
  get children() { return this.childNodes.filter((n) => n.nodeType === 1); }
  get childElementCount() { return this.children.length; }
  get firstElementChild() { return this.children[0] || null; }
  get lastElementChild() { const c = this.children; return c[c.length - 1] || null; }
  get nextElementSibling() { let n = this.nextSibling; while (n && n.nodeType !== 1) n = n.nextSibling; return n; }
  get previousElementSibling() { let n = this.previousSibling; while (n && n.nodeType !== 1) n = n.previousSibling; return n; }
  get isConnected() { for (let x = this; x; x = x.parentNode) if (x.nodeType === 9) return true; return false; }
  contains(n) { for (let x = n; x; x = x.parentNode) if (x === this) return true; return false; }
  appendChild(n) { return this.insertBefore(n, null); }
  append(...ns) { ns.forEach((n) => this.appendChild(typeof n === 'string' ? this.ownerDocument.createTextNode(n) : n)); }
  prepend(...ns) { ns.reverse().forEach((n) => this.insertBefore(typeof n === 'string' ? this.ownerDocument.createTextNode(n) : n, this.firstChild)); }
  insertBefore(n, ref) {
    if (n.nodeType === 11) { const filhos = n.childNodes.slice(); filhos.forEach((f) => this.insertBefore(f, ref)); return n; }
    if (n.parentNode) n.parentNode.removeChild(n);
    const idx = ref ? this.childNodes.indexOf(ref) : this.childNodes.length;
    this.childNodes.splice(idx < 0 ? this.childNodes.length : idx, 0, n);
    n.parentNode = this;
    if (this.ownerDocument && this.ownerDocument._nav) this.ownerDocument._nav._mutou(this, [n], []);
    return n;
  }
  removeChild(n) {
    const i = this.childNodes.indexOf(n);
    if (i < 0) throw new Error('removeChild: não é filho deste nó');
    this.childNodes.splice(i, 1); n.parentNode = null;
    if (this.ownerDocument && this.ownerDocument._nav) this.ownerDocument._nav._mutou(this, [], [n]);
    return n;
  }
  replaceChild(novo, velho) { this.insertBefore(novo, velho); this.removeChild(velho); return velho; }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  replaceWith(...novos) { const pai = this.parentNode; if (!pai) return; novos.forEach((n) => pai.insertBefore(typeof n === 'string' ? this.ownerDocument.createTextNode(n) : n, this)); pai.removeChild(this); }
  get textContent() { return this.childNodes.map((n) => (n.nodeType === 8 ? '' : n.textContent)).join(''); }
  set textContent(t) { while (this.childNodes.length) this.removeChild(this.childNodes[0]); if (String(t) !== '') this.appendChild(this.ownerDocument.createTextNode(String(t))); }
  getRootNode() { let x = this; while (x.parentNode) x = x.parentNode; return x; }
}

class Texto extends No {
  constructor(doc, dados) { super(doc); this.nodeType = 3; this.nodeName = '#text'; this.data = dados; }
  get textContent() { return this.data; }
  set textContent(t) { this.data = String(t); }
  get nodeValue() { return this.data; }
  cloneNode() { return new Texto(this.ownerDocument, this.data); }
}
class Comentario extends No {
  constructor(doc, dados) { super(doc); this.nodeType = 8; this.nodeName = '#comment'; this.data = dados; }
  cloneNode() { return new Comentario(this.ownerDocument, this.data); }
}
class Fragmento extends No {
  constructor(doc) { super(doc); this.nodeType = 11; this.nodeName = '#document-fragment'; }
  querySelector(s) { return consultar(this, s, false); }
  querySelectorAll(s) { return consultar(this, s, true); }
  getElementById(id) { return consultar(this, '#' + id, false); }
  cloneNode() { const f = new Fragmento(this.ownerDocument); this.childNodes.forEach((n) => f.appendChild(n.cloneNode(true))); return f; }
}

class Elemento extends No {
  constructor(doc, tag) {
    super(doc); this.nodeType = 1; this.tag = tag.toLowerCase(); this.tagName = tag.toUpperCase(); this.nodeName = this.tagName; this.localName = this.tag;
    this._attrs = {}; this._estilo = null; this._hover = false; this.__ret = null;
  }
  // atributos
  getAttribute(n) { n = n.toLowerCase(); return Object.prototype.hasOwnProperty.call(this._attrs, n) ? this._attrs[n] : null; }
  setAttribute(n, v) { n = n.toLowerCase(); this._attrs[n] = String(v); if (n === 'style') this._estilo = null; }
  removeAttribute(n) { delete this._attrs[n.toLowerCase()]; if (n.toLowerCase() === 'style') this._estilo = null; }
  hasAttribute(n) { return this.getAttribute(n) !== null; }
  toggleAttribute(n, forca) { const ter = forca === undefined ? !this.hasAttribute(n) : !!forca; if (ter) this.setAttribute(n, ''); else this.removeAttribute(n); return ter; }
  get attributes() { return Object.keys(this._attrs).map((n) => ({name: n, value: this._attrs[n]})); }
  get id() { return this.getAttribute('id') || ''; }
  set id(v) { this.setAttribute('id', v); }
  get className() { return this.getAttribute('class') || ''; }
  set className(v) { this.setAttribute('class', v); }
  get classList() {
    const el = this;
    const lista = () => el.className.split(/\s+/).filter(Boolean);
    const gravar = (l) => el.setAttribute('class', l.join(' '));
    return {
      add: (...c) => { const l = lista(); c.forEach((x) => { if (!l.includes(x)) l.push(x); }); gravar(l); },
      remove: (...c) => gravar(lista().filter((x) => !c.includes(x))),
      toggle: (c, forca) => { const tem = lista().includes(c); const quer = forca === undefined ? !tem : !!forca; if (quer && !tem) el.classList.add(c); if (!quer && tem) el.classList.remove(c); return quer; },
      contains: (c) => lista().includes(c),
      replace: (a, b) => { const l = lista(); const i = l.indexOf(a); if (i < 0) return false; l[i] = b; gravar(l); return true; },
      get length() { return lista().length; }, item: (i) => lista()[i] || null, toString: () => el.className,
    };
  }
  get dataset() {
    const el = this;
    return new Proxy({}, {
      get: (t, p) => { if (typeof p !== 'string') return undefined; const v = el.getAttribute('data-' + kebab(p)); return v === null ? undefined : v; },
      set: (t, p, v) => { el.setAttribute('data-' + kebab(p), v); return true; },
      deleteProperty: (t, p) => { el.removeAttribute('data-' + kebab(p)); return true; },
      has: (t, p) => el.hasAttribute('data-' + kebab(String(p))),
      ownKeys: () => Object.keys(el._attrs).filter((n) => n.startsWith('data-')).map((n) => camel(n.slice(5))),
      getOwnPropertyDescriptor: (t, p) => (el.hasAttribute('data-' + kebab(String(p))) ? {enumerable: true, configurable: true, value: el.getAttribute('data-' + kebab(String(p)))} : undefined),
    });
  }
  get style() {
    const el = this;
    if (!el._estilo) {
      el._estilo = {};
      (el.getAttribute('style') || '').split(';').forEach((d) => { const i = d.indexOf(':'); if (i > 0) el._estilo[camel(d.slice(0, i).trim())] = d.slice(i + 1).trim(); });
    }
    const gravar = () => { el._attrs.style = Object.keys(el._estilo).filter((k) => el._estilo[k] !== '').map((k) => kebab(k) + ': ' + el._estilo[k]).join('; '); };
    return new Proxy(el._estilo, {
      get: (t, p) => {
        if (p === 'cssText') return Object.keys(t).filter((k) => t[k] !== '').map((k) => kebab(k) + ': ' + t[k] + ';').join(' ');
        if (p === 'setProperty') return (k, v) => { t[camel(k)] = String(v); gravar(); };
        if (p === 'removeProperty') return (k) => { delete t[camel(k)]; gravar(); };
        if (p === 'getPropertyValue') return (k) => t[camel(k)] || '';
        return typeof p === 'string' && p in t ? t[p] : '';
      },
      set: (t, p, v) => {
        if (p === 'cssText') { Object.keys(t).forEach((k) => delete t[k]); String(v).split(';').forEach((d) => { const i = d.indexOf(':'); if (i > 0) t[camel(d.slice(0, i).trim())] = d.slice(i + 1).trim(); }); }
        else t[p] = String(v);
        gravar(); return true;
      },
    });
  }
  get hidden() { return this.hasAttribute('hidden'); }
  set hidden(v) { this.toggleAttribute('hidden', !!v); }
  get title() { return this.getAttribute('title') || ''; }
  set title(v) { this.setAttribute('title', v); }
  get lang() { return this.getAttribute('lang') || ''; }
  get tabIndex() { return parseInt(this.getAttribute('tabindex') || '0', 10); }
  set tabIndex(v) { this.setAttribute('tabindex', v); }
  get open() { return this.hasAttribute('open'); }
  set open(v) { this.toggleAttribute('open', !!v); }
  // <dialog>: só existe com a opção `janela: true`; sem ela o navegador de mentira é um navegador antigo, e a pergunta cai no confirm() (nav.confirmacoes)
  get showModal() {
    if (this.tag !== 'dialog' || !this.ownerDocument._nav.opcoes.janela) return undefined;
    return () => { if (this.open) throw new Error('InvalidStateError: a janela já está aberta'); this._antes = this.ownerDocument.activeElement; this.open = true; };
  }
  close(valor) {
    if (!this.open) return;
    if (valor !== undefined) this.returnValue = valor;
    this.open = false;
    if (this._antes && this._antes.focus) this._antes.focus();
    setImmediate(() => despachar(this, new Evento('close')));
  }
  get href() { const h = this.getAttribute('href'); if (h === null) return ''; return new this.ownerDocument._nav.URL(h, this.ownerDocument.defaultView.location.href).href; }
  set href(v) { this.setAttribute('href', v); }
  get src() { return this.getAttribute('src') || ''; }
  set src(v) { this.setAttribute('src', v); }
  get clientWidth() { return this.__ret ? this.__ret.width : 0; }
  get offsetWidth() { return this.__ret ? this.__ret.width : 0; }
  get offsetHeight() { return this.__ret ? this.__ret.height : 0; }
  get scrollHeight() { return 0; }
  // "à vista": sem hidden e sem display:none (no próprio elemento ou em quem o contém), e fora das regras que o teste mandou esconder (nav.ocultar: o CSS não existe aqui)
  get offsetParent() {
    const regras = this.ownerDocument._nav.regrasDeOcultar;
    for (let x = this; x && x.nodeType === 1; x = x.parentNode) { if (x.hidden || x.style.display === 'none' || regras.some((r) => x.matches(r))) return null; }
    return this.ownerDocument.body;
  }
  get isContentEditable() { const v = this.getAttribute('contenteditable'); return v === '' || v === 'true'; }
  // árvore
  querySelector(s) { return consultar(this, s, false); }
  querySelectorAll(s) { return consultar(this, s, true); }
  getElementsByTagName(t) { t = t.toLowerCase(); return consultar(this, t === '*' ? '*' : t, true); }
  getElementsByClassName(c) { return consultar(this, '.' + c, true); }
  matches(s) { return dividirLista(s).some((sel) => casaSeletor(this, sel)); }
  closest(s) { for (let x = this; x && x.nodeType === 1; x = x.parentNode) if (x.matches(s)) return x; return null; }
  get innerHTML() { return this.childNodes.map(serializar).join(''); }
  set innerHTML(h) { while (this.childNodes.length) this.removeChild(this.childNodes[0]); const f = analisar(this.ownerDocument, String(h), this.tag); this.insertBefore(f, null); }
  get outerHTML() { return serializar(this); }
  replaceChildren(...ns) { while (this.childNodes.length) this.removeChild(this.childNodes[0]); this.append(...ns); }
  get content() {
    if (this.tag !== 'template') return undefined;
    if (!this._conteudo) { this._conteudo = new Fragmento(this.ownerDocument); this.childNodes.slice().forEach((n) => this._conteudo.appendChild(n)); }
    return this._conteudo;
  }
  insertAdjacentElement(onde, el) {
    if (onde === 'beforebegin') this.parentNode.insertBefore(el, this);
    else if (onde === 'afterbegin') this.insertBefore(el, this.firstChild);
    else if (onde === 'beforeend') this.appendChild(el);
    else if (onde === 'afterend') this.parentNode.insertBefore(el, this.nextSibling);
    else throw new Error('insertAdjacentElement: posição inválida');
    return el;
  }
  insertAdjacentHTML(onde, h) { const f = analisar(this.ownerDocument, h, this.tag); const filhos = f.childNodes.slice(); filhos.forEach((n) => this.insertAdjacentElement(onde, n)); }
  after(...ns) { ns.forEach((n) => this.parentNode.insertBefore(n, this.nextSibling)); }
  before(...ns) { ns.forEach((n) => this.parentNode.insertBefore(n, this)); }
  cloneNode(fundo) {
    const c = criarElemento(this.ownerDocument, this.tag);
    Object.keys(this._attrs).forEach((k) => { c._attrs[k] = this._attrs[k]; });
    if (this._valor !== undefined) c._valor = this._valor;
    if (this._marcado !== undefined) c._marcado = this._marcado;
    if (fundo) this.childNodes.forEach((f) => c.appendChild(f.cloneNode(true)));
    return c;
  }
  // medidas e foco
  getBoundingClientRect() { const r = this.__ret || {}; const e = {left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0}; Object.assign(e, r); e.x = e.left; e.y = e.top; return e; }
  scrollIntoView() { this.ownerDocument._nav.rolagens.push(this); }
  focus() {
    const doc = this.ownerDocument;
    if (doc.activeElement === this || this.disabled) return;
    const anterior = doc.activeElement;
    if (anterior && anterior !== doc.body) { anterior.dispatchEvent(new Evento('blur')); anterior.dispatchEvent(new Evento('focusout', {bubbles: true})); }
    doc._ativo = this;
    this.dispatchEvent(new Evento('focus')); this.dispatchEvent(new Evento('focusin', {bubbles: true}));
  }
  blur() {
    const doc = this.ownerDocument;
    if (doc.activeElement !== this) return;
    this.dispatchEvent(new Evento('blur')); this.dispatchEvent(new Evento('focusout', {bubbles: true}));
    doc._ativo = null;
  }
  click() { this.ownerDocument._nav.clicar(this); }
}

// campos de formulário --------------------------------------------------------------------------------------------
class Controle extends Elemento {
  constructor(doc, tag) { super(doc, tag); this._valor = undefined; this._marcado = undefined; this._msgPersonalizada = ''; }
  get type() {
    const t = (this.getAttribute('type') || '').toLowerCase();
    if (this.tag === 'button') return t === 'button' || t === 'reset' ? t : 'submit';
    if (this.tag === 'select') return this.hasAttribute('multiple') ? 'select-multiple' : 'select-one';
    if (this.tag === 'textarea') return 'textarea';
    return t || 'text';
  }
  set type(v) { this.setAttribute('type', v); }
  get name() { return this.getAttribute('name') || ''; }
  set name(v) { this.setAttribute('name', v); }
  get disabled() { return this.hasAttribute('disabled'); }
  set disabled(v) { this.toggleAttribute('disabled', !!v); }
  get required() { return this.hasAttribute('required'); }
  set required(v) { this.toggleAttribute('required', !!v); }
  get readOnly() { return this.hasAttribute('readonly'); }
  set readOnly(v) { this.toggleAttribute('readonly', !!v); }
  get placeholder() { return this.getAttribute('placeholder') || ''; }
  set placeholder(v) { this.setAttribute('placeholder', v); }
  get min() { return this.getAttribute('min') || ''; }
  set min(v) { this.setAttribute('min', v); }
  get max() { return this.getAttribute('max') || ''; }
  set max(v) { this.setAttribute('max', v); }
  get step() { return this.getAttribute('step') || ''; }
  set step(v) { this.setAttribute('step', v); }
  get maxLength() { return this.hasAttribute('maxlength') ? parseInt(this.getAttribute('maxlength'), 10) : -1; }
  get minLength() { return this.hasAttribute('minlength') ? parseInt(this.getAttribute('minlength'), 10) : -1; }
  get form() {
    const id = this.getAttribute('form');
    if (id) return this.ownerDocument.getElementById(id);
    return this.closest('form');
  }
  get labels() { return []; }
  get value() {
    if (this.tag === 'select') { const o = this.options.find((x) => x.selected); return o ? o.value : ''; }
    if (this.tag === 'textarea') return this._valor !== undefined ? this._valor : this.textContent;
    if (this._valor !== undefined) return this._valor;
    const v = this.getAttribute('value');
    if (v !== null) return v;
    return this.type === 'checkbox' || this.type === 'radio' ? 'on' : '';
  }
  set value(v) {
    if (this.tag === 'select') { const alvo = String(v); this.options.forEach((o) => { o._selecionada = (o.value === alvo); }); return; }
    this._valor = String(v);
  }
  get checked() { return this._marcado !== undefined ? this._marcado : this.hasAttribute('checked'); }
  set checked(v) {
    this._marcado = !!v;
    if (v && this.type === 'radio' && this.name) {
      const f = this.form;
      (f ? f.elements : this.ownerDocument.querySelectorAll('input')).forEach((o) => { if (o !== this && o.type === 'radio' && o.name === this.name) o._marcado = false; });
    }
  }
  get defaultValue() { return this.getAttribute('value') || ''; }
  get options() { return this.tag === 'select' ? consultar(this, 'option', true) : []; }
  get selectedIndex() { return this.options.findIndex((o) => o.selected); }
  set selectedIndex(i) { this.options.forEach((o, k) => { o._selecionada = (k === i); }); }
  get selectedOptions() { return this.options.filter((o) => o.selected); }
  add(opcao) { this.appendChild(opcao); }
  get valueAsNumber() { const n = parseFloat(this.value); return Number.isNaN(n) ? NaN : n; }
  select() {}
  setSelectionRange() {}
  setCustomValidity(msg) { this._msgPersonalizada = String(msg || ''); }
  get validity() {
    const v = {valueMissing: false, typeMismatch: false, patternMismatch: false, tooLong: false, tooShort: false, rangeUnderflow: false, rangeOverflow: false, stepMismatch: false, badInput: false, customError: !!this._msgPersonalizada};
    if (this.tag !== 'button' && this.type !== 'hidden' && !this.disabled && !this.readOnly) {
      if (this.required) v.valueMissing = (this.type === 'checkbox' || this.type === 'radio') ? !this.checked : this.value === '';
      if (this.type === 'number' && this.value !== '') {
        const n = parseFloat(this.value);
        if (this.min !== '' && n < parseFloat(this.min)) v.rangeUnderflow = true;
        if (this.max !== '' && n > parseFloat(this.max)) v.rangeOverflow = true;
      }
      if (this.maxLength >= 0 && this.value.length > this.maxLength) v.tooLong = true;
      if (this.getAttribute('pattern') && this.value !== '' && !new RegExp('^(?:' + this.getAttribute('pattern') + ')$').test(this.value)) v.patternMismatch = true;
    }
    v.valid = !Object.keys(v).some((k) => v[k]);
    return v;
  }
  get validationMessage() { return this._msgPersonalizada || (this.validity.valid ? '' : 'Valor inválido.'); }
  get willValidate() { return this.tag !== 'button' && this.type !== 'hidden' && !this.disabled; }
  checkValidity() {
    const v = this.validity;
    if (!v.valid) this.dispatchEvent(new Evento('invalid', {cancelable: true}));
    return v.valid;
  }
  reportValidity() { return this.checkValidity(); }
}
class Opcao extends Controle {
  constructor(doc) { super(doc, 'option'); this._selecionada = undefined; }
  get value() { const v = this.getAttribute('value'); return v !== null ? v : this.textContent; }
  set value(v) { this.setAttribute('value', v); }
  get text() { return this.textContent; }
  set text(t) { this.textContent = t; }
  get selected() {
    if (this._selecionada !== undefined) return this._selecionada;
    if (this.hasAttribute('selected')) return true;
    const sel = this.closest('select');
    if (!sel) return false;
    const todas = sel.options;
    return !todas.some((o) => o._selecionada === true || (o._selecionada === undefined && o.hasAttribute('selected'))) && todas[0] === this;
  }
  set selected(v) { this._selecionada = !!v; }
  get disabled() { return this.hasAttribute('disabled'); }
  set disabled(v) { this.toggleAttribute('disabled', !!v); }
}
class Formulario extends Elemento {
  get elements() {
    const proprios = consultar(this, 'input, select, textarea, button', true);
    const id = this.getAttribute('id');
    const de_fora = id ? consultar(this.ownerDocument, '[form]', true).filter((c) => c.getAttribute('form') === id && !this.contains(c)) : [];
    const lista = proprios.filter((c) => !c.getAttribute('form') || c.getAttribute('form') === id).concat(de_fora);
    // como no navegador, o campo também se acha pelo nome ou pelo id (form.elements.leitura); com vários de mesmo nome vem a lista
    lista.forEach((c) => {
      [c.getAttribute('name'), c.getAttribute('id')].filter(Boolean).forEach((chave) => {
        if (/^\d+$/.test(chave) || chave in Array.prototype || chave === 'length') return;
        if (!(chave in lista)) lista[chave] = c; else if (lista[chave] !== c) lista[chave] = [].concat(lista[chave], c);
      });
    });
    return lista;
  }
  get method() { const m = (this.getAttribute('method') || 'get').toLowerCase(); return m === 'post' ? 'post' : 'get'; }
  set method(v) { this.setAttribute('method', v); }
  get action() { return this.getAttribute('action') || ''; }
  set action(v) { this.setAttribute('action', v); }
  get length() { return this.elements.length; }
  checkValidity() {
    let ok = true;
    this.elements.forEach((c) => { if (c.willValidate && !c.validity.valid) { ok = false; c.dispatchEvent(new Evento('invalid', {cancelable: true})); } });
    return ok;
  }
  reportValidity() { return this.checkValidity(); }
  submit() { this.ownerDocument._nav._registrarEnvio(this, null); }
  requestSubmit(botao) { this.ownerDocument._nav._enviarComEventos(this, botao || null); }
  reset() { this.elements.forEach((c) => { c._valor = undefined; c._marcado = undefined; }); }
}

function criarElemento(doc, tag) {
  tag = tag.toLowerCase();
  if (tag === 'form') return new Formulario(doc, tag);
  if (tag === 'option') return new Opcao(doc);
  if (tag === 'input' || tag === 'select' || tag === 'textarea' || tag === 'button') return new Controle(doc, tag);
  return new Elemento(doc, tag);
}

// ---------------------------------------------------------------------------------------------------------------- HTML
function analisar(doc, html, contexto) {
  const frag = new Fragmento(doc);
  const pilha = [frag];
  const topo = () => pilha[pilha.length - 1];
  const re = /<!--([\s\S]*?)-->|<!doctype[^>]*>|<\/([a-zA-Z][\w-]*)\s*>|<([a-zA-Z][\w-]*)((?:\s+[^\s"'<>\/=]+(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'=<>`]+))?)*)\s*(\/?)>/gi;
  let i = 0, m;
  const texto = (t) => { if (t !== '') topo().appendChild(new Texto(doc, decodificar(t))); };
  while ((m = re.exec(html))) {
    texto(html.slice(i, m.index));
    i = re.lastIndex;
    if (m[1] !== undefined) { topo().appendChild(new Comentario(doc, m[1])); continue; }
    if (m[2]) {
      const tag = m[2].toLowerCase();
      for (let k = pilha.length - 1; k > 0; k--) { if (pilha[k].tag === tag) { pilha.length = k; break; } }
      continue;
    }
    if (!m[3]) continue;
    const tag = m[3].toLowerCase();
    while (FECHA_SOZINHA.has(tag) && topo().tag === tag) pilha.pop();
    const el = criarElemento(doc, tag);
    const reAttr = /([^\s"'<>\/=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g;
    let a;
    while ((a = reAttr.exec(m[4] || ''))) el._attrs[a[1].toLowerCase()] = decodificar(a[2] !== undefined ? a[2] : a[3] !== undefined ? a[3] : a[4] !== undefined ? a[4] : '');
    topo().appendChild(el);
    if (VAZIAS.has(tag) || m[5]) continue;
    if (TEXTO_CRU.has(tag) || TEXTO_COM_ENTIDADES.has(tag)) {
      const fim = new RegExp('</' + tag + '\\s*>', 'i'); fim.lastIndex = 0;
      const resto = html.slice(i); const f = fim.exec(resto);
      const conteudo = f ? resto.slice(0, f.index) : resto;
      if (conteudo !== '') el.appendChild(new Texto(doc, TEXTO_CRU.has(tag) ? conteudo : decodificar(conteudo)));
      i += f ? f.index + f[0].length : resto.length; re.lastIndex = i;
      continue;
    }
    pilha.push(el);
  }
  texto(html.slice(i));
  return frag;
}
function serializar(n) {
  if (n.nodeType === 3) return n.parentNode && TEXTO_CRU.has(n.parentNode.tag) ? n.data : escapar(n.data);
  if (n.nodeType === 8) return '<!--' + n.data + '-->';
  const atributos = Object.keys(n._attrs).map((k) => ' ' + k + '="' + escaparAtributo(n._attrs[k]) + '"').join('');
  if (VAZIAS.has(n.tag)) return '<' + n.tag + atributos + '>';
  return '<' + n.tag + atributos + '>' + n.childNodes.map(serializar).join('') + '</' + n.tag + '>';
}

// ---------------------------------------------------------------------------------------------------------------- documento
class Documento extends No {
  constructor(nav) {
    super(null); this.ownerDocument = this; this._navegador = nav; this.nodeType = 9; this.nodeName = '#document'; this._ativo = null; this._mouseEm = null;
    this.cookie = ''; this.readyState = 'complete'; this.referrer = nav.opcoes.referrer || ''; this.title = '';
  }
  get _nav() { return this._navegador; }
  get documentElement() { return this.children[0] || null; }
  get body() { const h = this.documentElement; return h ? consultar(h, 'body', false) : null; }
  get head() { const h = this.documentElement; return h ? consultar(h, 'head', false) : null; }
  get activeElement() { return this._ativo || this.body; }
  get forms() { return consultar(this, 'form', true); }
  get scrollingElement() { return this.documentElement; }
  createElement(tag) { return criarElemento(this, tag); }
  createTextNode(t) { return new Texto(this, String(t)); }
  createDocumentFragment() { return new Fragmento(this); }
  createComment(t) { return new Comentario(this, String(t)); }
  importNode(n, fundo) { return n.cloneNode(!!fundo); }
  getElementById(id) { return consultar(this, '#' + id, false); }
  querySelector(s) { return consultar(this, s, false); }
  querySelectorAll(s) { return consultar(this, s, true); }
  getElementsByTagName(t) { return consultar(this, t, true); }
  getElementsByClassName(c) { return consultar(this, '.' + c, true); }
  hasFocus() { return true; }
}

class Armazem {
  constructor() { this._m = new Map(); }
  getItem(k) { return this._m.has(String(k)) ? this._m.get(String(k)) : null; }
  setItem(k, v) { this._m.set(String(k), String(v)); }
  removeItem(k) { this._m.delete(String(k)); }
  clear() { this._m.clear(); }
  get length() { return this._m.size; }
  key(i) { return Array.from(this._m.keys())[i] || null; }
}

class Janela extends AlvoDeEventos {}

// ---------------------------------------------------------------------------------------------------------------- o navegador
function criarNavegador(opcoes) {
  opcoes = opcoes || {};
  const nav = {opcoes, erros: [], envios: [], navegacoes: [], confirmacoes: [], alertas: [], pedidos: [], rolagens: [], registros: [], regrasDeOcultar: [], agora: opcoes.agora || Date.UTC(2026, 10, 20, 12, 0, 0), URL: URL};
  const janela = new Janela();
  const url = new URL(opcoes.url || 'http://127.0.0.1:8740/pagina');
  nav.window = janela;
  janela.window = janela; janela.self = janela; janela.top = janela; janela.parent = janela; janela.globalThis = janela;
  janela.innerWidth = (opcoes.viewport || {}).largura || 1280; janela.innerHeight = (opcoes.viewport || {}).altura || 800;
  janela.scrollY = 0; janela.scrollX = 0; janela.devicePixelRatio = 1;
  nav.rolagensDaJanela = [];
  janela.scrollTo = function (x, y) { nav.rolagensDaJanela.push([x, y]); }; janela.scroll = janela.scrollTo;
  janela.localStorage = new Armazem(); janela.sessionStorage = new Armazem();
  Object.entries(opcoes.localStorage || {}).forEach(([k, v]) => janela.localStorage.setItem(k, v));
  Object.entries(opcoes.sessionStorage || {}).forEach(([k, v]) => janela.sessionStorage.setItem(k, v));
  janela.navigator = {userAgent: 'navegador-de-mentira', language: 'pt-BR', clipboard: {writeText: () => Promise.resolve()}};
  janela.location = {
    get href() { return url.href; }, set href(v) { nav.navegacoes.push(String(v)); },
    get pathname() { return url.pathname; }, get search() { return url.search; }, get hash() { return url.hash; }, get origin() { return url.origin; }, get host() { return url.host; },
    assign: (v) => { nav.navegacoes.push(String(v)); }, replace: (v) => { nav.navegacoes.push(String(v)); }, reload: () => { nav.navegacoes.push('(recarregar)'); }, toString: () => url.href,
  };
  janela.history = {replaceState() {}, pushState() {}, back: () => nav.navegacoes.push('(voltar)'), length: 1};
  janela.matchMedia = (q) => ({matches: !!(opcoes.midia && opcoes.midia[q]), media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}});
  janela.getComputedStyle = (el) => {
    const e = el.style, d = e.display || (['div', 'p', 'section', 'form', 'ul', 'table', 'tr'].includes(el.tag) ? 'block' : 'inline');
    return {display: d, flexDirection: e.flexDirection || 'row', gridTemplateColumns: e.gridTemplateColumns || 'none', getPropertyValue: (k) => e[camel(k)] || ''};
  };
  janela.crypto = {randomUUID: () => nodeCrypto.randomUUID(), getRandomValues: (a) => nodeCrypto.randomFillSync(a)};
  janela.confirm = (msg) => { nav.confirmacoes.push(String(msg)); return typeof opcoes.confirma === 'function' ? !!opcoes.confirma(String(msg)) : opcoes.confirma !== false; };
  janela.alert = (msg) => { nav.alertas.push(String(msg)); };
  janela.fetch = (u, init) => {
    nav.pedidos.push({url: String(u), init: init || null});
    const resposta = typeof opcoes.fetch === 'function' ? opcoes.fetch(String(u), init || {}) : {status: 404, corpo: ''};
    if (resposta && resposta.pendente) return new Promise(() => {});                                 // a resposta nunca chega
    if (resposta && resposta.erro) return Promise.reject(new TypeError('Failed to fetch'));          // rede caída
    return Promise.resolve(resposta).then((r) => {
      const corpo = r && r.corpo !== undefined ? r.corpo : r;
      const status = (r && r.status !== undefined) ? r.status : 200;
      return {ok: status >= 200 && status < 300, status, type: (r && r.tipo) || 'basic', redirected: !!(r && r.redirecionada), url: String(u), json: () => Promise.resolve(typeof corpo === 'string' ? JSON.parse(corpo) : JSON.parse(JSON.stringify(corpo))), text: () => Promise.resolve(typeof corpo === 'string' ? corpo : JSON.stringify(corpo))};
    });
  };
  janela.performance = {getEntriesByType: (t) => (t === 'navigation' ? [{type: opcoes.tipoDeNavegacao || 'navigate'}] : []), now: () => relogio, mark() {}, measure() {}};
  janela.requestAnimationFrame = (f) => janela.setTimeout(f, 16);
  janela.cancelAnimationFrame = (id) => janela.clearTimeout(id);
  janela.queueMicrotask = queueMicrotask;
  janela.URL = URL; janela.URLSearchParams = URLSearchParams; janela.TextEncoder = TextEncoder; janela.console = {log() {}, warn() {}, error: (...a) => nav.registros.push(a.join(' ')), info() {}, debug() {}};
  janela.addEventListener = AlvoDeEventos.prototype.addEventListener.bind(janela);
  janela.removeEventListener = AlvoDeEventos.prototype.removeEventListener.bind(janela);
  janela.dispatchEvent = (ev) => despachar(janela, ev);

  // tempo virtual
  let relogio = 0, proximoId = 1; const temporizadores = [];
  janela.setTimeout = (fn, ms) => { const id = proximoId++; temporizadores.push({id, vence: relogio + (ms || 0), fn, ordem: id}); return id; };
  janela.setInterval = (fn, ms) => { const id = proximoId++; temporizadores.push({id, vence: relogio + (ms || 0), fn, ordem: id, cada: Math.max(1, ms || 1)}); return id; };
  janela.clearTimeout = (id) => { const i = temporizadores.findIndex((t) => t.id === id); if (i >= 0) temporizadores.splice(i, 1); };
  janela.clearInterval = janela.clearTimeout;
  nav.avancar = async function (ms) {
    const fim = relogio + (ms || 0);
    await nav.aguardar();
    for (;;) {
      const devidos = temporizadores.filter((t) => t.vence <= fim).sort((a, b) => a.vence - b.vence || a.ordem - b.ordem);
      if (!devidos.length) break;
      const t = devidos[0];
      relogio = Math.max(relogio, t.vence); nav.agora = (opcoes.agora || Date.UTC(2026, 10, 20, 12, 0, 0)) + relogio;
      if (t.cada) { t.vence = relogio + t.cada; } else { temporizadores.splice(temporizadores.indexOf(t), 1); }
      try { t.fn(); } catch (erro) { nav.erros.push('temporizador: ' + (erro && erro.stack ? erro.stack.split('\n').slice(0, 3).join(' | ') : erro)); }
      await nav.aguardar();
    }
    relogio = fim; nav.agora = (opcoes.agora || Date.UTC(2026, 10, 20, 12, 0, 0)) + relogio;
  };
  nav.aguardar = async function () { for (let i = 0; i < 6; i++) await new Promise((r) => setImmediate(r)); };
  nav.temporizadoresPendentes = () => temporizadores.length;
  const DataVirtual = class extends Date { constructor(...a) { if (a.length === 0) super(nav.agora); else super(...a); } static now() { return nav.agora; } };
  janela.Date = DataVirtual;

  // MutationObserver (só childList): avisa depois de cada inserção ou retirada dentro do que foi observado
  const observadores = [];
  janela.MutationObserver = class { constructor(f) { this.f = f; } observe(alvo, o) { observadores.push({obs: this, alvo, o: o || {}}); } disconnect() { const i = observadores.findIndex((x) => x.obs === this); if (i >= 0) observadores.splice(i, 1); } };
  nav._mutou = function (pai, adicionados, removidos) {
    observadores.forEach((x) => {
      if (!x.o.childList) return;
      if (pai === x.alvo || (x.o.subtree && x.alvo.contains(pai))) queueMicrotask(() => { try { x.obs.f([{type: 'childList', target: pai, addedNodes: adicionados, removedNodes: removidos}], x.obs); } catch (erro) { nav.erros.push('MutationObserver: ' + erro); } });
    });
  };

  // documento e classes do DOM
  const doc = new Documento(nav);
  doc.defaultView = janela;
  janela.document = doc;
  const tudo = analisar(doc, opcoes.html || '<!doctype html><html><head></head><body></body></html>', 'html');
  tudo.childNodes.slice().forEach((n) => { if (n.nodeType === 1) doc.appendChild(n); });
  if (!doc.documentElement) { doc.appendChild(criarElemento(doc, 'html')); }
  if (!doc.body) { const b = criarElemento(doc, 'body'); doc.documentElement.appendChild(b); }
  doc.documentElement.getBoundingClientRect = function () { return {left: 0, top: 0, right: janela.innerWidth, bottom: janela.innerHeight, width: janela.innerWidth, height: janela.innerHeight}; };
  Object.defineProperty(doc.documentElement, 'clientWidth', {get: () => janela.innerWidth});
  janela.Node = No; janela.Element = Elemento; janela.HTMLElement = Elemento; janela.HTMLFormElement = Formulario;
  janela.HTMLInputElement = Controle; janela.HTMLSelectElement = Controle; janela.HTMLButtonElement = Controle; janela.HTMLTextAreaElement = Controle; janela.Text = Texto;
  janela.Event = Evento;
  janela.CustomEvent = class extends Evento { constructor(t, o) { super(t, o); } };
  janela.KeyboardEvent = class extends Evento { constructor(t, o) { super(t, Object.assign({bubbles: true, cancelable: true}, o)); } };
  janela.MouseEvent = class extends Evento { constructor(t, o) { super(t, Object.assign({bubbles: true, cancelable: true}, o)); } };
  janela.Option = function (texto, valor, padrao, selecionada) {
    const o = new Opcao(doc);
    if (texto !== undefined) o.appendChild(doc.createTextNode(String(texto)));
    if (valor !== undefined) o.setAttribute('value', valor);
    if (padrao) o.setAttribute('selected', '');
    if (selecionada) o._selecionada = true;
    return o;
  };
  janela.FormData = class {
    constructor(form) {
      this._e = [];
      if (form) form.elements.forEach((c) => {
        if (!c.name || c.disabled || c.type === 'submit' || c.type === 'button' || c.type === 'reset' || c.tag === 'button') return;
        if ((c.type === 'checkbox' || c.type === 'radio') && !c.checked) return;
        if (c.tag === 'select' && c.type === 'select-multiple') c.selectedOptions.forEach((o) => this._e.push([c.name, o.value])); else this._e.push([c.name, c.value]);
      });
    }
    append(k, v) { this._e.push([String(k), String(v)]); }
    get(k) { const e = this._e.find((x) => x[0] === k); return e ? e[1] : null; }
    getAll(k) { return this._e.filter((x) => x[0] === k).map((x) => x[1]); }
    has(k) { return this._e.some((x) => x[0] === k); }
    entries() { return this._e[Symbol.iterator](); }
    [Symbol.iterator]() { return this._e[Symbol.iterator](); }
  };
  nav.document = doc;

  // envio de formulário e cliques
  nav._registrarEnvio = function (form, botao) {
    const dados = [];
    form.elements.forEach((c) => {
      if (!c.name || c.disabled || c.type === 'button' || c.type === 'reset') return;
      if (c.type === 'submit' || c.tag === 'button') { if (c !== botao) return; }
      if ((c.type === 'checkbox' || c.type === 'radio') && !c.checked) return;
      if (c.tag === 'select' && c.type === 'select-multiple') c.selectedOptions.forEach((o) => dados.push([c.name, o.value])); else dados.push([c.name, c.value]);
    });
    const acao = (botao && botao.getAttribute('formaction')) || form.getAttribute('action') || url.pathname;
    nav.envios.push({form, botao, acao, metodo: form.method, dados, campos: Object.fromEntries(dados.map(([k, v]) => [k, v])), todos: dados.reduce((o, [k, v]) => { (o[k] = o[k] || []).push(v); return o; }, {})});
  };
  nav._enviarComEventos = function (form, botao) {
    if (!form.checkValidity()) return false;
    const ev = new Evento('submit', {bubbles: true, cancelable: true}); ev.submitter = botao;
    if (!despachar(form, ev)) return false;
    nav._registrarEnvio(form, botao);
    return true;
  };
  nav.clicar = function (el, opc) {
    if (!el) throw new Error('clicar: o elemento não existe');
    if (el.disabled) return false;
    const ev = new janela.MouseEvent('click', Object.assign({detail: 1}, opc || {}));
    let desfazer = null;
    if (el.tag === 'input' && el.type === 'checkbox') { const antes = el.checked; el.checked = !antes; desfazer = () => { el.checked = antes; }; }
    if (el.tag === 'input' && el.type === 'radio') { const antes = el.checked; el.checked = true; desfazer = () => { el.checked = antes; }; }
    const livre = despachar(el, ev);
    if (!livre) { if (desfazer) desfazer(); return false; }
    if (el.tag === 'input' && (el.type === 'checkbox' || el.type === 'radio')) { el.dispatchEvent(new Evento('input', {bubbles: true})); el.dispatchEvent(new Evento('change', {bubbles: true})); }
    // o que o navegador faz sozinho: botão envia, link navega, rótulo clica no campo, resumo abre e fecha
    let alvo = el;
    while (alvo && alvo.nodeType === 1 && !['button', 'a', 'label', 'summary', 'input'].includes(alvo.tag)) alvo = alvo.parentNode;
    if (!alvo || alvo.nodeType !== 1) return true;
    if ((alvo.tag === 'button' && alvo.type === 'submit') || (alvo.tag === 'input' && alvo.type === 'submit')) { const f = alvo.form; if (f) nav._enviarComEventos(f, alvo); }
    else if (alvo.tag === 'a' && alvo.hasAttribute('href')) nav.navegacoes.push(alvo.href);
    else if (alvo.tag === 'summary' && alvo.parentNode && alvo.parentNode.tag === 'details') alvo.parentNode.open = !alvo.parentNode.open;
    else if (alvo.tag === 'label') { const campo = alvo.getAttribute('for') ? doc.getElementById(alvo.getAttribute('for')) : consultar(alvo, 'input, select, textarea', false); if (campo && campo !== el) nav.clicar(campo); }
    if (alvo.tag === 'input' || alvo.tag === 'select' || alvo.tag === 'textarea') alvo.focus();
    return true;
  };
  nav.passarMouse = function (el, relacionado) {
    const antes = doc._mouseEm;
    if (antes && antes !== el) { const s = new janela.MouseEvent('mouseout', {relatedTarget: el}); despachar(antes, s); }
    doc._mouseEm = el;
    if (el) despachar(el, new janela.MouseEvent('mouseover', {relatedTarget: antes || relacionado || null}));
  };
  nav.tirarMouse = function () { const antes = doc._mouseEm; if (antes) { despachar(antes, new janela.MouseEvent('mouseout', {relatedTarget: null})); doc._mouseEm = null; } };
  nav.digitar = function (el, texto) { el.focus(); el.value = texto; el.dispatchEvent(new Evento('input', {bubbles: true})); };
  nav.mudar = function (el, valor) { if (valor !== undefined) el.value = valor; el.dispatchEvent(new Evento('input', {bubbles: true})); el.dispatchEvent(new Evento('change', {bubbles: true})); };
  nav.escolher = nav.mudar;
  nav.tecla = function (el, tecla, opc) {
    const alvo = el || doc.activeElement;
    const ev = new janela.KeyboardEvent('keydown', Object.assign({key: tecla}, opc || {}));
    const livre = despachar(alvo, ev);
    despachar(alvo, new janela.KeyboardEvent('keyup', Object.assign({key: tecla}, opc || {})));
    const aberta = tecla === 'Escape' && opcoes.janela && consultar(doc, 'dialog[open]', false);
    if (aberta) aberta.close();                                             // Esc fecha a janela sem mudar o returnValue, como no navegador
    if (livre && tecla === 'Enter' && alvo.tag === 'input' && alvo.form) {
      const botao = consultar(alvo.form, 'button, input[type="submit"]', true).find((b) => b.type === 'submit' && !b.disabled);
      if (botao) nav.clicar(botao); else nav._enviarComEventos(alvo.form, null);
    }
    return livre;
  };
  nav.enviar = function (form) { return nav._enviarComEventos(form, null); };
  nav.focar = (el) => el.focus();
  nav.ocultar = (...seletores) => { nav.regrasDeOcultar.push(...seletores); };
  nav.consultar = (s) => doc.querySelector(s);
  nav.consultarTodos = (s) => doc.querySelectorAll(s);

  // roda os scripts: cada um no mesmo "mundo" da janela (o que um declara fica visível para o seguinte, como numa página)
  vm.createContext(janela);
  nav.executar = function (codigo, nome) {
    try { vm.runInContext(codigo, janela, {filename: nome || 'script'}); } catch (erro) { nav.erros.push((nome || 'script') + ': ' + (erro && erro.stack ? erro.stack.split('\n').slice(0, 3).join(' | ') : erro)); }
  };
  nav.carregar = function (arquivo, pasta) {
    const caminho = path.isAbsolute(arquivo) ? arquivo : path.join(pasta || opcoes.pastaDosScripts || '.', arquivo);
    nav.executar(fs.readFileSync(caminho, 'utf8'), path.basename(caminho));
  };
  // os blocos de dados (<script type="application/json">) ficam no HTML; os <script src> da tela rodam na ordem em que aparecem
  nav.carregarOsScriptsDaTela = function (pasta) {
    consultar(doc, 'script', true).forEach((s) => {
      const src = s.getAttribute('src');
      if (src && src.startsWith('/static/js/')) nav.carregar(src.slice('/static/js/'.length), pasta);
    });
  };
  nav.aoCarregar = function () {
    doc.readyState = 'complete';
    despachar(doc, new Evento('DOMContentLoaded', {bubbles: true}));
    janela.dispatchEvent(new Evento('load'));
    janela.dispatchEvent(Object.assign(new Evento('pageshow'), {persisted: false}));
  };
  return nav;
}

module.exports = {criarNavegador, Evento};

// ---------------------------------------------------------------------------------------------------------------- linha de comando
// o Python manda um JSON pela entrada: {html, url, pastaDosScripts, scripts: [nomes], cenario: "corpo de uma função assíncrona", opcoes: {...}}; a saída é um JSON com o que o cenário devolveu
if (require.main === module) {
  const entrada = JSON.parse(fs.readFileSync(0, 'utf8'));
  const opcoes = Object.assign({html: entrada.html, url: entrada.url, pastaDosScripts: entrada.pastaDosScripts}, entrada.opcoes || {});
  // respostas: [começo do endereço, resposta, (opcional) o que o pedido tem de ter no 2º argumento do fetch, ex.: {"redirect": "manual"}]; vale a primeira que combina
  if (entrada.respostas) opcoes.fetch = function (u, init) { for (const [prefixo, corpo, quando] of entrada.respostas) { if (u.startsWith(prefixo) && (!quando || Object.entries(quando).every(([k, v]) => (init || {})[k] === v))) return corpo; } return {status: 404, corpo: ''}; };
  if (entrada.confirmar !== undefined) opcoes.confirma = entrada.confirmar;
  const nav = criarNavegador(opcoes);
  (async function () {
    (entrada.scripts || []).forEach((s) => nav.carregar(s));
    if (entrada.dosScriptsDaTela) nav.carregarOsScriptsDaTela();
    nav.aoCarregar();
    await nav.aguardar();
    const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
    const cenario = new AsyncFunction('nav', 'document', 'window', entrada.cenario);
    let resultado, falha = null;
    try { resultado = await cenario(nav, nav.document, nav.window); } catch (erro) { falha = String(erro && erro.stack ? erro.stack : erro); }
    process.stdout.write(JSON.stringify({resultado, falha, erros: nav.erros, registros: nav.registros}));
  })();
}
