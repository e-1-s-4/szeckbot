export const SUPPORTED_UI_LOCALES = ["en", "es", "pt-BR", "fr", "de"] as const;

export type UiLocale = (typeof SUPPORTED_UI_LOCALES)[number];

export const LOCALE_STORAGE_KEY = "szeckbot_locale";

export const LOCALE_LABELS: Record<UiLocale, string> = {
  en: "English",
  es: "Español",
  "pt-BR": "Português",
  fr: "Français",
  de: "Deutsch",
};

export interface UiDictionary {
  tabs: {
    player: string;
    filters: string;
    stats: string;
    overview: string;
    commands: string;
    deploy: string;
  };
  auth: {
    signIn: string;
    signOut: string;
    botOnline: string;
    botOffline: string;
    languageLabel: string;
  };
  activity: {
    connecting: string;
    stageReady: string;
    stageHint: string;
    openConsole: string;
    tabs: {
      queue: string;
      lyrics: string;
      trivia: string;
      room: string;
    };
    searchPlaceholder: string;
    find: string;
    add: string;
    playNow: string;
    playNext: string;
    queueAll: string;
    smartDjPlaceholder: string;
    smartDjRun: string;
    radioStations: string;
    upcomingTracks: string;
    smartShuffle: string;
    shuffleQueue: string;
    reverseQueue: string;
    dedupeQueue: string;
    clearQueue: string;
    confirmClear: string;
    filterQueuePlaceholder: string;
    libraryTitle: string;
    voiceTarget: string;
    volumeLabel: string;
    startTrivia: string;
    roundsLabel: string;
    queueEmpty: string;
    noLyrics: string;
    startForLyrics: string;
    triviaStage: string;
    voiceListeners: string;
    quickFilters: string;
    skip: string;
    vote: string;
    listenBrowser: string;
    muteBrowser: string;
    notForMe: string;
  };
}

export const UI_TRANSLATIONS: Record<UiLocale, UiDictionary> = {
  en: {
    tabs: {
      player: "Live Player",
      filters: "Filter Studio",
      stats: "Wrapped & Stats",
      overview: "Runtime & DB",
      commands: "Commands",
      deploy: "Deployment",
    },
    auth: {
      signIn: "Sign in",
      signOut: "Sign out",
      botOnline: "Bot Online",
      botOffline: "Bot Offline",
      languageLabel: "Interface language",
    },
    activity: {
      connecting: "Connecting to Discord Activity...",
      stageReady: "Stage Ready",
      stageHint: "Search or add a song in Queue below",
      openConsole: "Open Companion Console",
      tabs: {
        queue: "Queue",
        lyrics: "Lyrics",
        trivia: "Trivia",
        room: "Room & Filters",
      },
      searchPlaceholder: "Search songs or paste URL...",
      find: "Find",
      add: "Add",
      playNow: "Play",
      playNext: "Next",
      queueAll: "Queue All",
      smartDjPlaceholder: "Smart DJ vibe (e.g. late-night synthwave)...",
      smartDjRun: "Smart DJ",
      radioStations: "Radio Stations",
      upcomingTracks: "Upcoming Tracks",
      smartShuffle: "Smart Shuffle",
      shuffleQueue: "Shuffle",
      reverseQueue: "Reverse",
      dedupeQueue: "Dedupe",
      clearQueue: "Clear",
      confirmClear: "Confirm Clear",
      filterQueuePlaceholder: "Filter queue...",
      libraryTitle: "Playlists & Favorites",
      voiceTarget: "Voice Channel",
      volumeLabel: "Volume",
      startTrivia: "Start Trivia",
      roundsLabel: "Rounds",
      queueEmpty: "Queue is empty.",
      noLyrics: "No synced lyrics found for this track.",
      startForLyrics: "Start a track to follow lyrics.",
      triviaStage: "Music Trivia Stage",
      voiceListeners: "Voice Listeners",
      quickFilters: "Quick DSP Filter",
      skip: "Skip",
      vote: "Vote",
      listenBrowser: "Listen in Browser",
      muteBrowser: "Mute Browser Sync",
      notForMe: "Not for me",
    },
  },
  es: {
    tabs: {
      player: "Reproductor",
      filters: "Estudio DSP",
      stats: "Resumen y Stats",
      overview: "Estado y BD",
      commands: "Comandos",
      deploy: "Despliegue",
    },
    auth: {
      signIn: "Iniciar sesión",
      signOut: "Cerrar sesión",
      botOnline: "Bot en línea",
      botOffline: "Bot desconectado",
      languageLabel: "Idioma de interfaz",
    },
    activity: {
      connecting: "Conectando con Discord Activity...",
      stageReady: "Escenario listo",
      stageHint: "Busca o añade una canción en la cola",
      openConsole: "Abrir Consola Companion",
      tabs: {
        queue: "Cola",
        lyrics: "Letras",
        trivia: "Trivia",
        room: "Sala y Filtros",
      },
      searchPlaceholder: "Buscar canciones o pegar enlace...",
      find: "Buscar",
      add: "Añadir",
      playNow: "Reproducir",
      playNext: "Siguiente",
      queueAll: "Añadir todo",
      smartDjPlaceholder: "Estilo Smart DJ (ej. synthwave nocturno)...",
      smartDjRun: "DJ Inteligente",
      radioStations: "Estaciones de Radio",
      upcomingTracks: "Próximas canciones",
      smartShuffle: "Mezcla inteligente",
      shuffleQueue: "Aleatorio",
      reverseQueue: "Invertir",
      dedupeQueue: "Sin duplicados",
      clearQueue: "Limpiar",
      confirmClear: "Confirmar",
      filterQueuePlaceholder: "Filtrar cola...",
      libraryTitle: "Listas y Favoritos",
      voiceTarget: "Canal de voz",
      volumeLabel: "Volumen",
      startTrivia: "Iniciar Trivia",
      roundsLabel: "Rondas",
      queueEmpty: "La cola está vacía.",
      noLyrics: "No se encontraron letras sincronizadas.",
      startForLyrics: "Reproduce una pista para ver las letras.",
      triviaStage: "Escenario de Trivia Musical",
      voiceListeners: "Oyentes en voz",
      quickFilters: "Filtro DSP rápido",
      skip: "Saltar",
      vote: "Votar",
      listenBrowser: "Escuchar en navegador",
      muteBrowser: "Silenciar navegador",
      notForMe: "No es para mí",
    },
  },
  "pt-BR": {
    tabs: {
      player: "Player ao Vivo",
      filters: "Estúdio DSP",
      stats: "Resumo e Stats",
      overview: "Execução e BD",
      commands: "Comandos",
      deploy: "Implantação",
    },
    auth: {
      signIn: "Entrar",
      signOut: "Sair",
      botOnline: "Bot Online",
      botOffline: "Bot Offline",
      languageLabel: "Idioma da interface",
    },
    activity: {
      connecting: "Conectando ao Discord Activity...",
      stageReady: "Palco Pronto",
      stageHint: "Pesquise ou adicione uma música na fila",
      openConsole: "Abrir Console Companion",
      tabs: {
        queue: "Fila",
        lyrics: "Letras",
        trivia: "Trivia",
        room: "Sala e Filtros",
      },
      searchPlaceholder: "Buscar músicas ou colar link...",
      find: "Buscar",
      add: "Adicionar",
      playNow: "Tocar",
      playNext: "A seguir",
      queueAll: "Adicionar tudo",
      smartDjPlaceholder: "Clima Smart DJ (ex. synthwave noturno)...",
      smartDjRun: "Smart DJ",
      radioStations: "Estações de Rádio",
      upcomingTracks: "Próximas faixas",
      smartShuffle: "Aleatório inteligente",
      shuffleQueue: "Embaralhar",
      reverseQueue: "Inverter",
      dedupeQueue: "Deduplicar",
      clearQueue: "Limpar",
      confirmClear: "Confirmar",
      filterQueuePlaceholder: "Filtrar fila...",
      libraryTitle: "Playlists e Favoritos",
      voiceTarget: "Canal de voz",
      volumeLabel: "Volume",
      startTrivia: "Iniciar Trivia",
      roundsLabel: "Rodadas",
      queueEmpty: "A fila está vazia.",
      noLyrics: "Nenhuma letra sincronizada encontrada.",
      startForLyrics: "Inicie uma faixa para acompanhar a letra.",
      triviaStage: "Palco de Trivia Musical",
      voiceListeners: "Ouvintes na chamada",
      quickFilters: "Filtro DSP rápido",
      skip: "Pular",
      vote: "Votar",
      listenBrowser: "Ouvir no navegador",
      muteBrowser: "Silenciar navegador",
      notForMe: "Não curti",
    },
  },
  fr: {
    tabs: {
      player: "Lecteur Direct",
      filters: "Studio DSP",
      stats: "Bilan & Stats",
      overview: "Système et BD",
      commands: "Commandes",
      deploy: "Déploiement",
    },
    auth: {
      signIn: "Connexion",
      signOut: "Déconnexion",
      botOnline: "Bot en ligne",
      botOffline: "Bot hors ligne",
      languageLabel: "Langue de l'interface",
    },
    activity: {
      connecting: "Connexion à Discord Activity...",
      stageReady: "Scène prête",
      stageHint: "Recherchez ou ajoutez un titre ci-dessous",
      openConsole: "Ouvrir la console Companion",
      tabs: {
        queue: "File d'attente",
        lyrics: "Paroles",
        trivia: "Quiz",
        room: "Salon et Filtres",
      },
      searchPlaceholder: "Rechercher un titre ou coller un lien...",
      find: "Chercher",
      add: "Ajouter",
      playNow: "Lire",
      playNext: "Suivant",
      queueAll: "Tout ajouter",
      smartDjPlaceholder: "Ambiance Smart DJ (ex. synthwave nocturne)...",
      smartDjRun: "DJ Intelligent",
      radioStations: "Stations Radio",
      upcomingTracks: "Titres à suivre",
      smartShuffle: "Lecture aléatoire",
      shuffleQueue: "Mélanger",
      reverseQueue: "Inverser",
      dedupeQueue: "Dédupliquer",
      clearQueue: "Vider",
      confirmClear: "Confirmer",
      filterQueuePlaceholder: "Filtrer la file...",
      libraryTitle: "Playlists et Favoris",
      voiceTarget: "Salon vocal",
      volumeLabel: "Volume",
      startTrivia: "Lancer le Quiz",
      roundsLabel: "Manches",
      queueEmpty: "La file d'attente est vide.",
      noLyrics: "Aucune parole synchronisée trouvée.",
      startForLyrics: "Lancez un titre pour afficher les paroles.",
      triviaStage: "Quiz Musical",
      voiceListeners: "Auditeurs en vocal",
      quickFilters: "Filtre DSP rapide",
      skip: "Passer",
      vote: "Voter",
      listenBrowser: "Écouter ici",
      muteBrowser: "Couper le son",
      notForMe: "Pas pour moi",
    },
  },
  de: {
    tabs: {
      player: "Live-Player",
      filters: "Filter-Studio",
      stats: "Wrapped & Stats",
      overview: "Laufzeit & DB",
      commands: "Befehle",
      deploy: "Deployment",
    },
    auth: {
      signIn: "Anmelden",
      signOut: "Abmelden",
      botOnline: "Bot Online",
      botOffline: "Bot Offline",
      languageLabel: "Sprache der Oberfläche",
    },
    activity: {
      connecting: "Verbinde mit Discord Activity...",
      stageReady: "Bühne bereit",
      stageHint: "Suche oder füge unten einen Titel hinzu",
      openConsole: "Companion-Konsole öffnen",
      tabs: {
        queue: "Warteschlange",
        lyrics: "Songtexte",
        trivia: "Quiz",
        room: "Raum & Filter",
      },
      searchPlaceholder: "Titel suchen oder Link einfügen...",
      find: "Suchen",
      add: "Hinzufügen",
      playNow: "Abspielen",
      playNext: "Nächster",
      queueAll: "Alle hinzufügen",
      smartDjPlaceholder: "Smart-DJ-Stimmung (z. B. Late-Night Synthwave)...",
      smartDjRun: "Smart-DJ",
      radioStations: "Radiosender",
      upcomingTracks: "Nächste Titel",
      smartShuffle: "Smart Shuffle",
      shuffleQueue: "Zufall",
      reverseQueue: "Umkehren",
      dedupeQueue: "Duplikate",
      clearQueue: "Leeren",
      confirmClear: "Bestätigen",
      filterQueuePlaceholder: "Warteschlange filtern...",
      libraryTitle: "Playlists & Favoriten",
      voiceTarget: "Sprachkanal",
      volumeLabel: "Lautstärke",
      startTrivia: "Quiz starten",
      roundsLabel: "Runden",
      queueEmpty: "Die Warteschlange ist leer.",
      noLyrics: "Keine synchronisierten Songtexte gefunden.",
      startForLyrics: "Starte einen Titel für Songtexte.",
      triviaStage: "Musik-Quiz-Bühne",
      voiceListeners: "Zuhörer im Sprachkanal",
      quickFilters: "Schnell-DSP-Filter",
      skip: "Überspringen",
      vote: "Abstimmen",
      listenBrowser: "Im Browser hören",
      muteBrowser: "Browser-Audio aus",
      notForMe: "Nicht mein Fall",
    },
  },
};

export function resolveUiLocale(raw?: string | null, fallback: UiLocale = "en"): UiLocale {
  if (!raw || typeof raw !== "string") {
    return fallback;
  }
  const normalized = raw.trim().replace(/_/g, "-").toLowerCase();
  if (!normalized) {
    return fallback;
  }
  if (normalized === "pt-br" || normalized.startsWith("pt")) {
    return "pt-BR";
  }
  if (normalized.startsWith("es")) {
    return "es";
  }
  if (normalized.startsWith("fr")) {
    return "fr";
  }
  if (normalized.startsWith("de")) {
    return "de";
  }
  if (normalized.startsWith("en")) {
    return "en";
  }
  return fallback;
}

export function getUiDictionary(locale?: string | null): UiDictionary {
  return UI_TRANSLATIONS[resolveUiLocale(locale)];
}

const LOCALE_CHANGE_EVENT = "szeckbot-locale-change";

export function readStoredUiLocale(): UiLocale {
  if (typeof window === "undefined") {
    return "en";
  }
  try {
    const saved = window.localStorage.getItem(LOCALE_STORAGE_KEY);
    return resolveUiLocale(saved || window.navigator.language, "en");
  } catch {
    return "en";
  }
}

export function writeStoredUiLocale(next: UiLocale): void {
  if (typeof window === "undefined") {
    return;
  }
  try {
    window.localStorage.setItem(LOCALE_STORAGE_KEY, next);
    window.dispatchEvent(new Event(LOCALE_CHANGE_EVENT));
  } catch {
    // ignore storage unavailability
  }
}

export function subscribeUiLocale(callback: () => void): () => void {
  if (typeof window === "undefined") {
    return () => {};
  }
  const onChange = () => callback();
  window.addEventListener("storage", onChange);
  window.addEventListener(LOCALE_CHANGE_EVENT, onChange);
  return () => {
    window.removeEventListener("storage", onChange);
    window.removeEventListener(LOCALE_CHANGE_EVENT, onChange);
  };
}
