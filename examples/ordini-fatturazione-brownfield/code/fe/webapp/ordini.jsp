<%-- Rif. ultima modifica: OF-2047 --%>
<%@ page contentType="text/html; charset=ISO-8859-1" %>
<%@ page import="java.util.*, java.math.BigDecimal, java.text.SimpleDateFormat" %>
<%@ page import="it.demo.of.ordini.*, it.demo.of.common.BusinessException" %>
<%!
    // Escape minimo per l'HTML (ogni pagina ha la sua copia).
    private static String h(String s) {
        if (s == null) {
            return "";
        }
        return s.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll("\"", "&quot;");
    }

    private static Date leggiData(String testo) throws java.text.ParseException {
        if (testo == null || testo.trim().length() == 0) {
            return null;
        }
        return new SimpleDateFormat("dd/MM/yyyy").parse(testo.trim());
    }

    private static long leggiNumero(String testo) {
        try {
            return Long.parseLong(testo.trim());
        } catch (Exception e) {
            return 0;
        }
    }
%>
<%
    String utente = (String) session.getAttribute("utente");
    if (utente == null) {
        response.sendError(HttpServletResponse.SC_UNAUTHORIZED);
        return;
    }
    request.setCharacterEncoding("ISO-8859-1");

    OrderService orderService = new OrderService();
    String messaggio = null;
    String errore = null;

    // --- inserimento di un nuovo ordine (POST dalla scheda in fondo alla pagina) ---------------
    if ("POST".equals(request.getMethod()) && "nuovo".equals(request.getParameter("azione"))) {
        long codCliNuovo = leggiNumero(request.getParameter("codCli"));
        List<OrderLine> righe = new ArrayList<OrderLine>();
        for (int i = 1; i <= 5; i++) {
            String art = request.getParameter("art_" + i);
            String qta = request.getParameter("qta_" + i);
            if (art == null || art.trim().length() == 0) {
                continue;
            }
            OrderLine riga = new OrderLine();
            riga.setIdArt(leggiNumero(art));
            riga.setQta((int) leggiNumero(qta));
            righe.add(riga);
        }
        try {
            Order creato = orderService.creaOrdine(codCliNuovo, righe, utente);
            messaggio = "Ordine " + creato.getNumOrdine() + " creato.";
        } catch (BusinessException e) {
            errore = e.getCodice() + ": " + e.getMessage();
        }
    }

    // --- filtri dell'elenco ---------------------------------------------------------------------
    String pCliente = request.getParameter("codCliente");
    String pStato = request.getParameter("stato");
    String pDal = request.getParameter("dal");
    String pAl = request.getParameter("al");

    Long filtroCliente = null;
    if (pCliente != null && pCliente.trim().length() > 0) {
        filtroCliente = Long.valueOf(leggiNumero(pCliente));
    }
    OrderStatus filtroStato = null;
    if (pStato != null && pStato.trim().length() > 0) {
        filtroStato = OrderStatus.fromCodice(pStato.trim());
    }
    Date filtroDal = null;
    Date filtroAl = null;
    try {
        filtroDal = leggiData(pDal);
        filtroAl = leggiData(pAl);
    } catch (java.text.ParseException e) {
        errore = "Data del filtro non valida (gg/mm/aaaa).";
    }

    List<Order> ordini = orderService.cerca(filtroCliente, filtroStato, filtroDal, filtroAl);
    SimpleDateFormat fmt = new SimpleDateFormat("dd/MM/yyyy");
%>
<html>
<head>
<title>Ordini</title>
<script type="text/javascript" src="js/comune.js"></script>
<script type="text/javascript" src="js/ordine.js"></script>
<style type="text/css">
  body { font-family: Verdana, Arial, sans-serif; font-size: 12px; margin: 16px; }
  table.elenco { border-collapse: collapse; width: 100%; }
  table.elenco th { background-color: #003366; color: #ffffff; text-align: left; padding: 3px 6px; }
  table.elenco td { border-bottom: 1px solid #cccccc; padding: 3px 6px; }
  .ok { color: #006600; font-weight: bold; }
  .ko { color: #aa0000; font-weight: bold; }
  td.err { color: #aa0000; }
</style>
</head>
<body>
<p><a href="menu.jsp">&laquo; Menu</a></p>
<h2>Ordini</h2>
<% if (messaggio != null) { %><p class="ok"><%= h(messaggio) %></p><% } %>
<% if (errore != null) { %><p class="ko"><%= h(errore) %></p><% } %>

<form name="filtro" method="get" action="ordini.jsp" onsubmit="return controllaFiltro(this)">
<table>
<tr>
  <td>Cliente</td><td><input type="text" name="codCliente" size="8" value="<%= h(pCliente) %>"></td>
  <td>Stato</td>
  <td>
    <select name="stato">
      <option value="">(tutti)</option>
<% for (OrderStatus s : OrderStatus.values()) { %>
      <option value="<%= s.getCodice() %>"<%= s == filtroStato ? " selected" : "" %>><%= s.getCodice() %> - <%= s.name() %></option>
<% } %>
    </select>
  </td>
  <td>Dal</td><td><input type="text" name="dal" size="10" value="<%= h(pDal) %>"></td><td class="err" id="dal_err"></td>
  <td>Al</td><td><input type="text" name="al" size="10" value="<%= h(pAl) %>"></td><td class="err" id="al_err"></td>
  <td><input type="submit" value="Cerca"></td>
</tr>
</table>
</form>

<table class="elenco" cellpadding="0" cellspacing="0">
<tr>
  <th>Numero</th><th>Cliente</th><th>Data</th><th>Stato</th><th align="right">Totale</th><th>Inserito da</th>
</tr>
<% for (Order o : ordini) { %>
<tr onmouseover="evidenzia(this, true)" onmouseout="evidenzia(this, false)">
  <td><a href="ordine-dettaglio.jsp?id=<%= o.getIdOrdine() %>"><%= h(o.getNumOrdine()) %></a></td>
  <td><%= h(o.getCompanyName()) %> (<%= o.getCodCli() %>)</td>
  <td><%= fmt.format(o.getDtOrdine()) %></td>
  <td><%= o.getStato().getCodice() %></td>
  <td align="right"><%= o.getTotOrdine() %></td>
  <td><%= h(o.getUtenteIns()) %></td>
</tr>
<% } %>
<% if (ordini.isEmpty()) { %>
<tr><td colspan="6"><i>Nessun ordine trovato.</i></td></tr>
<% } %>
</table>

<h3>Nuovo ordine</h3>
<form name="nuovoOrdine" method="post" action="ordini.jsp" onsubmit="return controllaOrdine(this)">
<input type="hidden" name="azione" value="nuovo">
<table>
<tr>
  <td>Cliente (codice)</td>
  <td><input type="text" name="codCli" size="8"></td><td class="err" id="codCli_err"></td>
</tr>
</table>
<table cellpadding="2">
<tr><th>#</th><th>Articolo (codice)</th><th>Quantita'</th><th>Prezzo</th><th>Importo</th><th></th></tr>
<% for (int i = 1; i <= 5; i++) { %>
<tr>
  <td><%= i %></td>
  <td><input type="text" name="art_<%= i %>" size="8"></td>
  <td><input type="text" name="qta_<%= i %>" size="6" onchange="aggiornaRiga(this.form, <%= i %>)"></td>
  <td><input type="text" name="prz_<%= i %>" size="8" onchange="aggiornaRiga(this.form, <%= i %>)"></td>
  <td id="imp_<%= i %>" align="right"></td>
  <td class="err" id="qta_<%= i %>_err"></td>
</tr>
<% } %>
<tr><td colspan="4" align="right">Totale provvisorio</td><td id="totale_provvisorio" align="right"></td><td></td></tr>
</table>
<p><input type="submit" value="Crea ordine"></p>
</form>
</body>
</html>
