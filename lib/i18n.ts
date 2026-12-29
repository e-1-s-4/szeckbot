export const SUPPORTED_UI_LOCALES = ["en", "de", "es", "fr", "pt-BR", "tr", "ja", "ru"] as const;

export type UiLocale = (typeof SUPPORTED_UI_LOCALES)[number];

export const LOCALE_STORAGE_KEY = "szeckbot_locale";

export const LOCALE_LABELS: Record<UiLocale, string> = {
  en: "English",
  de: "Deutsch",
  es: "Español",
  fr: "Français",
  "pt-BR": "Português",
  tr: "Türkçe",
  ja: "日本語",
  ru: "Русский",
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
  tr: {
    tabs: {
      player: "Canlı Oynatıcı",
      filters: "Filtre Stüdyosu",
      stats: "Wrapped & İstatistik",
      overview: "Çalışma & DB",
      commands: "Komutlar",
      deploy: "Kurulum",
    },
    auth: {
      signIn: "Giriş yap",
      signOut: "Çıkış yap",
      botOnline: "Bot Çevrimiçi",
      botOffline: "Bot Çevrimdışı",
      languageLabel: "Arayüz dili",
    },
    activity: {
      connecting: "Discord Activity'ye bağlanılıyor...",
      stageReady: "Sahne Hazır",
      stageHint: "Aşağıdaki Sıra sekmesinden şarkı arayın veya ekleyin",
      openConsole: "Yardımcı Konsolu Aç",
      tabs: {
        queue: "Sıra",
        lyrics: "Sözler",
        trivia: "Bilgi Yarışması",
        room: "Oda & Filtreler",
      },
      searchPlaceholder: "Şarkı ara veya URL yapıştır...",
      find: "Bul",
      add: "Ekle",
      playNow: "Çal",
      playNext: "Sonraki",
      queueAll: "Tümünü Ekle",
      smartDjPlaceholder: "Smart DJ havası (örn. gece synthwave)...",
      smartDjRun: "Smart DJ",
      radioStations: "Radyo İstasyonları",
      upcomingTracks: "Sıradaki Parçalar",
      smartShuffle: "Akıllı Karıştır",
      shuffleQueue: "Karıştır",
      reverseQueue: "Ters Çevir",
      dedupeQueue: "Tekrarları Sil",
      clearQueue: "Temizle",
      confirmClear: "Temizlemeyi Onayla",
      filterQueuePlaceholder: "Sırayı filtrele...",
      libraryTitle: "Çalma Listeleri & Favoriler",
      voiceTarget: "Ses Kanalı",
      volumeLabel: "Ses Düzeyi",
      startTrivia: "Yarışmayı Başlat",
      roundsLabel: "Turlar",
      queueEmpty: "Sıra boş.",
      noLyrics: "Bu parça için senkronize söz bulunamadı.",
      startForLyrics: "Sözleri takip etmek için bir parça başlatın.",
      triviaStage: "Müzik Yarışması Sahnesi",
      voiceListeners: "Ses Dinleyicileri",
      quickFilters: "Hızlı DSP Filtresi",
      skip: "Atla",
      vote: "Oy ver",
      listenBrowser: "Tarayıcıda Dinle",
      muteBrowser: "Tarayıcı Sesini Kapat",
      notForMe: "Bana göre değil",
    },
  },
  ja: {
    tabs: {
      player: "ライブプレイヤー",
      filters: "フィルタースタジオ",
      stats: "Wrapped・統計",
      overview: "稼働状況・DB",
      commands: "コマンド",
      deploy: "デプロイ",
    },
    auth: {
      signIn: "ログイン",
      signOut: "ログアウト",
      botOnline: "ボット稼働中",
      botOffline: "ボット停止中",
      languageLabel: "表示言語",
    },
    activity: {
      connecting: "Discord Activity に接続中...",
      stageReady: "ステージ準備完了",
      stageHint: "下のキューから曲を検索または追加してください",
      openConsole: "コンパニオンコンソールを開く",
      tabs: {
        queue: "キュー",
        lyrics: "歌詞",
        trivia: "トリビア",
        room: "ルーム・フィルター",
      },
      searchPlaceholder: "曲を検索または URL を貼り付け...",
      find: "検索",
      add: "追加",
      playNow: "再生",
      playNext: "次に再生",
      queueAll: "すべて追加",
      smartDjPlaceholder: "Smart DJ の雰囲気 (例: 夜のシンセウェーブ)...",
      smartDjRun: "Smart DJ",
      radioStations: "ラジオ局",
      upcomingTracks: "次の曲",
      smartShuffle: "スマートシャッフル",
      shuffleQueue: "シャッフル",
      reverseQueue: "反転",
      dedupeQueue: "重複削除",
      clearQueue: "クリア",
      confirmClear: "クリアを確認",
      filterQueuePlaceholder: "キューを絞り込む...",
      libraryTitle: "プレイリスト・お気に入り",
      voiceTarget: "ボイスチャンネル",
      volumeLabel: "音量",
      startTrivia: "トリビア開始",
      roundsLabel: "ラウンド",
      queueEmpty: "キューは空です。",
      noLyrics: "この曲の同期歌詞が見つかりません。",
      startForLyrics: "歌詞を表示するには曲を再生してください。",
      triviaStage: "音楽トリビアステージ",
      voiceListeners: "ボイス参加者",
      quickFilters: "クイック DSP フィルター",
      skip: "スキップ",
      vote: "投票",
      listenBrowser: "ブラウザで聴く",
      muteBrowser: "ブラウザ同期をミュート",
      notForMe: "合わない",
    },
  },
  ru: {
    tabs: {
      player: "Живой плеер",
      filters: "Студия фильтров",
      stats: "Wrapped и статистика",
      overview: "Работа и БД",
      commands: "Команды",
      deploy: "Развёртывание",
    },
    auth: {
      signIn: "Войти",
      signOut: "Выйти",
      botOnline: "Бот в сети",
      botOffline: "Бот не в сети",
      languageLabel: "Язык интерфейса",
    },
    activity: {
      connecting: "Подключение к Discord Activity...",
      stageReady: "Сцена готова",
      stageHint: "Найдите или добавьте трек во вкладке «Очередь»",
      openConsole: "Открыть консоль управления",
      tabs: {
        queue: "Очередь",
        lyrics: "Текст",
        trivia: "Викторина",
        room: "Комната и фильтры",
      },
      searchPlaceholder: "Поиск треков или вставьте URL...",
      find: "Найти",
      add: "Добавить",
      playNow: "Играть",
      playNext: "Следующим",
      queueAll: "Добавить всё",
      smartDjPlaceholder: "Настроение Smart DJ (напр. ночной синтвейв)...",
      smartDjRun: "Smart DJ",
      radioStations: "Радиостанции",
      upcomingTracks: "Далее в очереди",
      smartShuffle: "Умное перемешивание",
      shuffleQueue: "Перемешать",
      reverseQueue: "Развернуть",
      dedupeQueue: "Без дубликатов",
      clearQueue: "Очистить",
      confirmClear: "Подтвердить очистку",
      filterQueuePlaceholder: "Фильтр очереди...",
      libraryTitle: "Плейлисты и избранное",
      voiceTarget: "Голосовой канал",
      volumeLabel: "Громкость",
      startTrivia: "Начать викторину",
      roundsLabel: "Раунды",
      queueEmpty: "Очередь пуста.",
      noLyrics: "Синхронизированный текст не найден.",
      startForLyrics: "Включите трек, чтобы следить за текстом.",
      triviaStage: "Музыкальная викторина",
      voiceListeners: "Слушатели в канале",
      quickFilters: "Быстрый DSP-фильтр",
      skip: "Пропустить",
      vote: "Голосовать",
      listenBrowser: "Слушать в браузере",
      muteBrowser: "Заглушить браузер",
      notForMe: "Не для меня",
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
  if (normalized.startsWith("tr")) {
    return "tr";
  }
  if (normalized.startsWith("ja")) {
    return "ja";
  }
  if (normalized.startsWith("ru")) {
    return "ru";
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
