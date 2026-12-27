# Créditos, dependências e licenciamento

O SmartScanner by Junior é independente, usa DSD-neo como processo externo e inclui uma ponte experimental de PCM/metadados (SS1/SS2). Não é uma distribuição oficial do DSD-neo.

- [DSD-neo](https://github.com/arancormonk/dsd-neo), revisão [5a241e3](https://github.com/arancormonk/dsd-neo/commit/5a241e390fb2e5828be04a3068a80881580c1422): GPL-3.0-or-later para as contribuições declaradas; avisos e licenças por componente permanecem aplicáveis.
- [MBElib-neo](https://github.com/arancormonk/mbelib-neo), 2.6.16: GPL-2.0-or-later para as contribuições declaradas.
- [pffft-neo](https://github.com/arancormonk/pffft-neo), TETRA_crypto, librtlsdr, libusb, NumPy, SciPy, WebRTC VAD, SQLite, Python e bibliotecas Debian: termos próprios e avisos nos respectivos projetos.
- As pontes próprias SS1 e SS2 mantêm os avisos SPDX GPL-3.0-or-later. O patch preserva o contexto e avisos do código upstream, que permanece sob seus termos. Os fontes e avisos completos são obtidos diretamente dos autores no build local.

**Ressalvas:** o [levantamento upstream de licenciamento](https://github.com/arancormonk/dsd-neo/blob/5a241e390fb2e5828be04a3068a80881580c1422/legal/status.md) registra questões ainda abertas, incluindo BCH/EDACS não comercial, permissões de Golay, proveniência de fragmentos, tabelas ACELP/ETSI, fixtures e fornecimento de fonte correspondente. Não há garantia de que todos os componentes possam ser redistribuídos sob GPL. O instalador usa downloads diretos, não espelha as árvores de terceiros nem distribui binários. Isso reduz o risco de redistribuição indevida, mas não representa parecer jurídico nem autorização para redistribuir os motores compilados. Consulte os titulares/licenças antes de qualquer redistribuição desses motores. O build mantém os avisos e fontes localmente.

Uso exclusivamente para sinais que o operador esteja autorizado a receber e gravar. Não inclui chaves ou quebra de criptografia, e não concede autorização para divulgar comunicações de terceiros. 

Licença do código próprio da aplicação: **GPL-3.0-or-later**, conforme escolha do titular. Veja [LICENSE](../LICENSE) para o texto da GPL versão 3. Isso não altera os termos próprios de terceiros nem resolve as ressalvas upstream.
