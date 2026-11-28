# -*- coding: utf-8 -*-
"""Mi Centro Kodi: centro multimedia personal para contenidos propios o autorizados."""
import sys
import json
import os
import time
import datetime
import urllib.parse
import urllib.request
import urllib.error

import xbmc
import xbmcvfs
import xbmcaddon
import xbmcgui
import xbmcplugin

ADDON = xbmcaddon.Addon()
HANDLE = int(sys.argv[1])
BASE = sys.argv[0]
USER_AGENT = "MiCentroKodi/0.3.0 Kodi"
PROFILE = xbmcvfs.translatePath(ADDON.getAddonInfo("profile"))
FAV_FILE = os.path.join(PROFILE, "favorites.json")
RD_GRANT = "http://oauth.net/grant_type/device/1.0"


def setting(name):
    return ADDON.getSetting(name).strip()


def set_setting(name, value):
    ADDON.setSetting(name, str(value))


def notify(message, heading="Mi Centro Kodi"):
    xbmcgui.Dialog().notification(heading, str(message)[:180], xbmcgui.NOTIFICATION_INFO, 4500)


def plugin_url(**params):
    return BASE + "?" + urllib.parse.urlencode(params)


def http_json(url, data=None, headers=None, timeout=20):
    request_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        request_headers.update(headers)
    payload = urllib.parse.urlencode(data).encode("utf-8") if data is not None else None
    request = urllib.request.Request(url, data=payload, headers=request_headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8", "replace")
    try:
        return json.loads(raw)
    except ValueError:
        raise ValueError("El servicio ha devuelto una respuesta que no es JSON válido.")


def finish(content="videos", category=None):
    if category:
        xbmcplugin.setPluginCategory(HANDLE, category)
    xbmcplugin.setContent(HANDLE, content)
    xbmcplugin.addSortMethod(HANDLE, xbmcplugin.SORT_METHOD_LABEL)
    xbmcplugin.endOfDirectory(HANDLE)


def art(row):
    image = row.get("stream_icon") or row.get("cover") or row.get("cover_big") or ""
    return {"thumb": image, "icon": image or "DefaultVideo.png", "poster": image, "landscape": row.get("cover_big") or image, "fanart": row.get("backdrop_path") or image}


def folder(label, **params):
    item = xbmcgui.ListItem(label=label)
    item.setArt({"icon": "DefaultFolder.png", "thumb": "DefaultFolder.png"})
    xbmcplugin.addDirectoryItem(HANDLE, plugin_url(**params), item, True)


def load_favorites():
    try:
        with open(FAV_FILE, "r", encoding="utf-8") as stream:
            value = json.load(stream)
        return value if isinstance(value, list) else []
    except (OSError, ValueError):
        return []


def save_favorites(rows):
    os.makedirs(PROFILE, exist_ok=True)
    with open(FAV_FILE, "w", encoding="utf-8") as stream:
        json.dump(rows, stream, ensure_ascii=False, indent=2)


def toggle_favorite(entry):
    rows = load_favorites()
    key = entry.get("key")
    if any(row.get("key") == key for row in rows):
        rows = [row for row in rows if row.get("key") != key]
        notify("Quitado de favoritos")
    else:
        rows.append(entry)
        notify("Añadido a favoritos")
    save_favorites(rows)


def iptv_request(action, extra=None):
    host = setting("iptv_server").rstrip("/")
    username, password = setting("iptv_username"), setting("iptv_password")
    if not host or not username or not password:
        raise ValueError("Configura la dirección, el usuario y la contraseña en Ajustes IPTV.")
    if not host.startswith(("http://", "https://")):
        raise ValueError("La dirección debe comenzar por http:// o https://.")
    query = {"username": username, "password": password}
    if action:
        query["action"] = action
    if extra:
        query.update(extra)
    data = http_json(host + "/player_api.php?" + urllib.parse.urlencode(query))
    if isinstance(data, dict) and data.get("user_info", {}).get("auth") == 0:
        raise ValueError("El proveedor IPTV ha rechazado los datos de acceso.")
    return data


def stream_url(kind, stream_id, extension):
    host = setting("iptv_server").rstrip("/")
    user = urllib.parse.quote(setting("iptv_username"), safe="")
    password = urllib.parse.quote(setting("iptv_password"), safe="")
    folder_name = {"live": "live", "vod": "movie", "series": "series"}[kind]
    return "%s/%s/%s/%s/%s.%s" % (host, folder_name, user, password, stream_id, extension)


def add_playable(row, kind, title=None, show=None):
    stream_id = row.get("id") if kind == "series" else row.get("stream_id")
    if stream_id in (None, ""):
        return
    extension = row.get("container_extension") or ("ts" if kind == "live" else "mp4")
    name = title or row.get("name") or row.get("title") or "Sin título"
    item = xbmcgui.ListItem(label=name)
    item.setArt(art(row))
    item.setProperty("IsPlayable", "true")
    item.setInfo("video", {
        "title": name,
        "plot": row.get("plot") or row.get("description") or "",
        "genre": row.get("genre") or "",
        "year": row.get("year") or 0,
        "mediatype": "episode" if show else "video",
        "tvshowtitle": show or ""
    })
    favorite = {
        "key": kind + ":" + str(stream_id), "kind": kind, "id": str(stream_id),
        "title": name, "extension": extension,
        "image": row.get("stream_icon") or row.get("cover") or ""
    }
    commands = [("Añadir / quitar de favoritos", "RunPlugin(%s)" % plugin_url(
        action="toggle_fav", data=json.dumps(favorite)))]
    if kind == "live":
        commands.append(("Consultar programación", "RunPlugin(%s)" % plugin_url(
            action="epg", stream_id=stream_id, channel=name)))
    item.addContextMenuItems(commands)
    xbmcplugin.addDirectoryItem(HANDLE, stream_url(kind, stream_id, extension), item, False)


def show_categories(kind, mode=""):
    action = {
        "live": "get_live_categories",
        "vod": "get_vod_categories",
        "series": "get_series_categories"
    }[kind]
    rows = iptv_request(action)
    if not isinstance(rows, list):
        raise ValueError("El proveedor ha devuelto categorías en un formato no reconocido.")
    for row in rows:
        folder(row.get("category_name", "Sin categoría"), action=kind + "_items",
               category_id=row.get("category_id", ""), title=row.get("category_name", ""),
               mode=mode)
    finish("videos", "Guía de programación" if mode == "epg" else {
        "live": "Televisión en directo", "vod": "Películas", "series": "Series"
    }[kind])


def show_items(kind, category_id="", title="", mode=""):
    action = {
        "live": "get_live_streams",
        "vod": "get_vod_streams",
        "series": "get_series"
    }[kind]
    rows = iptv_request(action, {"category_id": category_id} if category_id else None)
    if not isinstance(rows, list):
        raise ValueError("La lista de contenidos del proveedor no tiene el formato esperado.")
    for row in rows:
        name = row.get("name", "Sin título")
        if kind == "series":
            item = xbmcgui.ListItem(label=name)
            item.setArt(art(row))
            xbmcplugin.addDirectoryItem(HANDLE, plugin_url(
                action="series_detail", series_id=row.get("series_id", ""), title=name), item, True)
        elif kind == "live" and mode == "epg":
            folder(name, action="epg", stream_id=row.get("stream_id", ""), channel=name)
        else:
            add_playable(row, kind)
    finish("videos", title or "Catálogo")


def show_series_detail(series_id, title):
    data = iptv_request("get_series_info", {"series_id": series_id})
    episodes = data.get("episodes", {}) if isinstance(data, dict) else {}
    for season in sorted(episodes, key=lambda value: int(value) if str(value).isdigit() else 9999):
        folder("Temporada " + str(season), action="season",
               series_id=series_id, season=season, title=title)
    finish("seasons", title)


def show_season(series_id, season, title):
    data = iptv_request("get_series_info", {"series_id": series_id})
    episodes = data.get("episodes", {}).get(str(season), [])
    for episode in episodes:
        name = episode.get("title") or "Episodio " + str(episode.get("episode_num", ""))
        add_playable(episode, "series", name, title)
    finish("episodes", title)


def show_epg(stream_id, channel):
    data = iptv_request("get_short_epg", {"stream_id": stream_id, "limit": 12})
    listings = data.get("epg_list", []) if isinstance(data, dict) else []
    if not listings:
        xbmcgui.Dialog().ok("Guía de programación", "El proveedor no ha facilitado programación para este canal.")
        return
    lines = []
    for programme in listings:
        start = programme.get("start") or programme.get("start_timestamp") or ""
        end = programme.get("end") or programme.get("stop_timestamp") or ""
        name = programme.get("title") or "Programa sin título"
        description = programme.get("description") or ""
        lines.append("%s  -  %s\n%s%s" % (
            start, end, name, ("\n" + description) if description else ""))
    xbmcgui.Dialog().textviewer("Programación: " + channel, "\n\n".join(lines))


def search_catalog():
    term = xbmcgui.Dialog().input("Buscar en el catálogo").strip().casefold()
    if not term:
        return finish()
    matches = 0
    for kind, action in (
        ("live", "get_live_streams"), ("vod", "get_vod_streams"), ("series", "get_series")
    ):
        try:
            rows = iptv_request(action)
        except Exception:
            continue
        if not isinstance(rows, list):
            continue
        for row in rows:
            if term in (row.get("name") or "").casefold():
                if kind == "series":
                    item = xbmcgui.ListItem(label=row.get("name", "Serie"))
                    item.setArt(art(row))
                    xbmcplugin.addDirectoryItem(HANDLE, plugin_url(
                        action="series_detail", series_id=row.get("series_id", ""),
                        title=row.get("name", "")), item, True)
                else:
                    add_playable(row, kind)
                matches += 1
    if not matches:
        notify("No hay coincidencias.")
    finish("videos", "Resultados")


def show_favorites():
    for row in load_favorites():
        item = xbmcgui.ListItem(label=row.get("title", "Favorito"))
        item.setArt({"thumb": row.get("image", ""), "icon": row.get("image", "")})
        item.setProperty("IsPlayable", "true")
        remove = "RunPlugin(%s)" % plugin_url(
            action="toggle_fav", data=json.dumps(row))
        item.addContextMenuItems([("Quitar de favoritos", remove)])
        url = stream_url(row.get("kind", "vod"), row.get("id"), row.get("extension", "mp4"))
        xbmcplugin.addDirectoryItem(HANDLE, url, item, False)
    finish("videos", "Mis favoritos")


def test_iptv_connection():
    data = iptv_request(None)
    info = data.get("user_info", {}) if isinstance(data, dict) else {}
    if not info or info.get("auth") == 0:
        raise ValueError("El proveedor no ha validado la cuenta IPTV.")
    status = info.get("status", "No indicado")
    username = info.get("username", setting("iptv_username"))
    expiry = info.get("exp_date")
    expiry_text = "No indicada"
    if expiry and str(expiry).isdigit() and int(expiry) > 0:
        expiry_text = datetime.datetime.fromtimestamp(int(expiry)).strftime("%d/%m/%Y")
    connections = info.get("max_connections", "No indicado")
    xbmcgui.Dialog().ok(
        "Conexión IPTV correcta",
        "Usuario: %s\nEstado: %s\nCaducidad: %s\nConexiones permitidas: %s" %
        (username, status, expiry_text, connections)
    )


def alldebrid_connect():
    pin_info = http_json("https://api.alldebrid.com/v4.1/pin/get")
    data = pin_info.get("data", {})
    if pin_info.get("status") != "success" or not data.get("pin") or not data.get("check"):
        raise ValueError("AllDebrid no ha podido generar el código de autorización.")
    pin, check = data["pin"], data["check"]
    user_url = data.get("user_url", "https://alldebrid.com/pin/")
    xbmcgui.Dialog().ok("Conectar AllDebrid",
        "Código: %s\n\nAbre esta dirección en el móvil u ordenador e introduce el código:\n%s\n\nVuelve aquí después." % (pin, user_url))
    progress = xbmcgui.DialogProgress()
    progress.create("AllDebrid", "Esperando la autorización de tu cuenta…")
    apikey = None
    try:
        for attempt in range(120):
            if progress.iscanceled():
                break
            result = http_json("https://api.alldebrid.com/v4/pin/check",
                               {"pin": pin, "check": check})
            if result.get("status") == "error":
                raise ValueError("El código de AllDebrid ha caducado o no es válido.")
            response = result.get("data", {})
            if response.get("apikey"):
                apikey = response["apikey"]
                break
            progress.update(int((attempt + 1) * 100 / 120),
                            "Autoriza el código en la web de AllDebrid.")
            xbmc.Monitor().waitForAbort(5)
    finally:
        progress.close()
    if not apikey:
        notify("Autorización cancelada o código caducado.")
        return
    check_user = http_json("https://api.alldebrid.com/v4/user",
                           headers={"Authorization": "Bearer " + apikey})
    if check_user.get("status") != "success":
        raise ValueError("AllDebrid no ha validado la cuenta.")
    set_setting("alldebrid_apikey", apikey)
    notify("AllDebrid conectado correctamente.")


def realdebrid_connect():
    application_id = setting("realdebrid_app_id")
    if not application_id:
        raise ValueError("Introduce primero el identificador de aplicación autorizado por Real-Debrid en Ajustes de servicios.")
    query = urllib.parse.urlencode({"client_id": application_id, "new_credentials": "yes"})
    device = http_json("https://api.real-debrid.com/oauth/v2/device/code?" + query)
    device_code = device.get("device_code")
    user_code = device.get("user_code")
    if not device_code or not user_code:
        raise ValueError("Real-Debrid no ha devuelto el código de dispositivo.")
    verify_url = device.get("verification_url", "https://real-debrid.com/device")
    xbmcgui.Dialog().ok("Conectar Real-Debrid",
        "Código de autorización: %s\n\nAbre esta dirección en el móvil u ordenador, introduce el código y acepta:\n%s" % (user_code, verify_url))
    interval = max(5, int(device.get("interval", 5)))
    expires = max(interval, int(device.get("expires_in", 1800)))
    progress = xbmcgui.DialogProgress()
    progress.create("Real-Debrid", "Esperando autorización…")
    credentials = None
    try:
        for elapsed in range(0, expires, interval):
            if progress.iscanceled():
                break
            url = "https://api.real-debrid.com/oauth/v2/device/credentials?" + urllib.parse.urlencode(
                {"client_id": application_id, "code": device_code})
            try:
                credentials = http_json(url)
                if credentials.get("client_id") and credentials.get("client_secret"):
                    break
            except urllib.error.HTTPError as error:
                if error.code not in (400, 401, 403):
                    raise
            progress.update(int(elapsed * 100 / expires),
                            "Autoriza el acceso en Real-Debrid.")
            xbmc.Monitor().waitForAbort(interval)
    finally:
        progress.close()
    if not credentials:
        notify("Autorización cancelada o caducada.")
        return
    token = http_json("https://api.real-debrid.com/oauth/v2/token", {
        "client_id": credentials["client_id"],
        "client_secret": credentials["client_secret"],
        "code": device_code,
        "grant_type": RD_GRANT
    })
    if not token.get("access_token") or not token.get("refresh_token"):
        raise ValueError("Real-Debrid no ha devuelto los tokens de acceso.")
    set_setting("realdebrid_user_client_id", credentials["client_id"])
    set_setting("realdebrid_user_client_secret", credentials["client_secret"])
    set_setting("realdebrid_access_token", token["access_token"])
    set_setting("realdebrid_refresh_token", token["refresh_token"])
    set_setting("realdebrid_token_expiry", int(time.time()) + int(token.get("expires_in", 3600)))
    notify("Real-Debrid conectado correctamente.")


def realdebrid_access_token():
    access = setting("realdebrid_access_token")
    refresh = setting("realdebrid_refresh_token")
    expiry = int(setting("realdebrid_token_expiry") or "0")
    if access and expiry > int(time.time()) + 60:
        return access
    client_id = setting("realdebrid_user_client_id")
    client_secret = setting("realdebrid_user_client_secret")
    if not refresh or not client_id or not client_secret:
        raise ValueError("Conecta primero tu cuenta Real-Debrid.")
    token = http_json("https://api.real-debrid.com/oauth/v2/token", {
        "client_id": client_id, "client_secret": client_secret,
        "code": refresh, "grant_type": RD_GRANT
    })
    if not token.get("access_token"):
        raise ValueError("No se ha podido renovar la autorización de Real-Debrid.")
    set_setting("realdebrid_access_token", token["access_token"])
    set_setting("realdebrid_refresh_token", token.get("refresh_token", refresh))
    set_setting("realdebrid_token_expiry", int(time.time()) + int(token.get("expires_in", 3600)))
    return token["access_token"]


def resolve_authorized_link():
    choice = xbmcgui.Dialog().select("Servicio para resolver el enlace", ["AllDebrid", "Real-Debrid"])
    if choice < 0:
        return
    link = xbmcgui.Dialog().input("Enlace propio o autorizado")
    if not link.strip().startswith(("http://", "https://")):
        notify("Introduce una dirección web válida.")
        return
    if choice == 0:
        apikey = setting("alldebrid_apikey")
        if not apikey:
            raise ValueError("Conecta primero tu cuenta AllDebrid.")
        result = http_json("https://api.alldebrid.com/v4/link/unlock",
                           {"link": link.strip()},
                           {"Authorization": "Bearer " + apikey})
        if result.get("status") != "success":
            raise ValueError("AllDebrid no ha podido resolver este enlace.")
        stream = result.get("data", {}).get("link")
    else:
        token = realdebrid_access_token()
        result = http_json("https://api.real-debrid.com/rest/1.0/unrestrict/link",
                           {"link": link.strip()},
                           {"Authorization": "Bearer " + token})
        stream = result.get("download") if isinstance(result, dict) else None
    if not stream:
        raise ValueError("El servicio no ha devuelto un enlace reproducible.")
    item = xbmcgui.ListItem(label="Enlace autorizado")
    item.setPath(stream)
    item.setProperty("IsPlayable", "true")
    xbmcplugin.setResolvedUrl(HANDLE, True, item)


def root():
    folder("TELEVISIÓN EN DIRECTO", action="categories", kind="live")
    folder("GUÍA DE PROGRAMACIÓN", action="categories", kind="live", mode="epg")
    folder("PELÍCULAS", action="categories", kind="vod")
    folder("SERIES", action="categories", kind="series")
    folder("BUSCAR", action="search")
    folder("MIS FAVORITOS", action="favorites")
    folder("Comprobar conexión IPTV", action="test_connection")
    folder("Resolver enlace propio o autorizado", action="resolve_link")
    folder("Conectar AllDebrid", action="connect_alldebrid")
    folder("Conectar Real-Debrid", action="connect_realdebrid")
    folder("Ajustes y cuentas", action="settings")
    finish("videos", "Mi Centro Kodi")


def run():
    params = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(sys.argv[2]).query))
    action = params.get("action")
    try:
        if not action:
            root()
        elif action == "settings":
            ADDON.openSettings()
            root()
        elif action == "categories":
            show_categories(params["kind"], params.get("mode", ""))
        elif action.endswith("_items"):
            show_items(action[:-6], params.get("category_id", ""),
                       params.get("title", ""), params.get("mode", ""))
        elif action == "series_detail":
            show_series_detail(params.get("series_id", ""), params.get("title", ""))
        elif action == "season":
            show_season(params.get("series_id", ""), params.get("season", ""),
                        params.get("title", ""))
        elif action == "epg":
            show_epg(params.get("stream_id", ""), params.get("channel", "Canal"))
        elif action == "test_connection":
            test_iptv_connection()
            root()
        elif action == "search":
            search_catalog()
        elif action == "favorites":
            show_favorites()
        elif action == "toggle_fav":
            toggle_favorite(json.loads(params.get("data", "{}")))
            xbmc.executebuiltin("Container.Refresh")
        elif action == "connect_alldebrid":
            alldebrid_connect()
            root()
        elif action == "connect_realdebrid":
            realdebrid_connect()
            root()
        elif action == "resolve_link":
            resolve_authorized_link()
    except urllib.error.HTTPError as error:
        notify("El servicio ha respondido con error HTTP " + str(error.code))
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
    except (urllib.error.URLError, TimeoutError) as error:
        notify("No se pudo conectar con el servicio: " + str(error))
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
    except Exception as error:
        notify(error)
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)


if __name__ == "__main__":
    run()
