/**
 * NesaMate - 3D Map & Digital Twin Manager (Three.js + GLTFLoader + OrbitControls)
 * Menangani visualisasi 3D model lingkungan taman Hutan UNESA, OrbitControls kamera,
 * penunjuk jalan/rute navigasi interaktif, dan sinkronisasi dengan tampilan 2D.
 */

class Nesa3DMapManager {
  constructor() {
    this.container = null;
    this.containerId = 'free-map-3d-container';
    this.scene = null;
    this.camera = null;
    this.renderer = null;
    this.controls = null;
    this.model = null;

    this.isLoaded = false;
    this.isLoading = false;
    this.isActive = false;
    this.loadError = null;

    this.animationId = null;
    this.clock = null;

    // Groups for modular scene organization
    this.modelGroup = null;
    this.routeGroup = null;
    this.poiGroup = null;
    this.sensorGroup = null;
    this.weatherGroup = null;

    // Lighting & dynamic environment references
    this.ambientLight = null;
    this.hemiLight = null;
    this.sunLight = null;
    this.fillLight = null;
    this.rainParticles = null;
    this.starField = null;
    this.cloudGroup = null;
    this.clouds = [];
    this.animatedAnimals = [];
    this.sensorBeacon = null;
    this.pendingEnvData = null;
    this.showEnvVisualization = false;

    // Navigation & route animation state
    this.activeRoute = null;
    this.routeTubeMesh = null;
    this.routePulseMeshes = [];
    this.destPinMesh = null;
    this.animatedDashes = [];

    // Raycaster for 3D POI interaction
    this.raycaster = null;
    this.mouse = null;
    this.poiSprites = [];

    // Rute taman bawaan berbasis koordinat GPS dataset resmi (spots.json)
    // Dikonversi otomatis ke ruang 3D menggunakan gpsTo3D()
    this.scenicRoutesGPS = {
      'hutan-loop': {
        name: 'Jalur Utama Konservasi Hutan',
        desc: 'Rute teduh mengitari vegetasi alami dan pepohonan rindang Hutan UNESA.',
        gpsPoints: [
          [-7.300793, 112.671071], // LOC011 Tugu Taman
          [-7.300756, 112.670951], // LOC008 Kandang Rusa
          [-7.300416, 112.670883], // LOC007 Penangkaran Hewan
          [-7.300440, 112.671475], // LOC004 Gazeboo 2
          [-7.300744, 112.671448], // LOC003 Gazeboo 1
          [-7.301034, 112.671424], // LOC002 Kandang Ayam
          [-7.301325, 112.671791]  // LOC001 Pusat Observasi Flora & Burung
        ]
      },
      'danau-loop': {
        name: 'Jalur Pejalan Kaki Tepi Danau',
        desc: 'Rute santai tepi air dengan panorama danau kampus yang asri.',
        gpsPoints: [
          [-7.300828, 112.670299], // LOC009 Danau Kecil Unesa
          [-7.300517, 112.670652], // LOC012 Zona Angsa & Bebek
          [-7.300744, 112.671448], // LOC003 Gazeboo 1
          [-7.300294, 112.671901], // LOC005 Danau Bunga Kertas
          [-7.300170, 112.671744]  // LOC006 Taman Jalan Setapak
        ]
      },
      'trekking-rimbun': {
        name: 'Jalur Trekking & Shelter Jagawana',
        desc: 'Rute eksplorasi dari kawasan FIP menuju pos observasi hayati dan danau.',
        gpsPoints: [
          [-7.301643, 112.670476], // LOC022 Mushola FIP
          [-7.301325, 112.671791], // LOC001 Pusat Observasi Flora & Burung
          [-7.301034, 112.671424], // LOC002 Kandang Ayam
          [-7.300294, 112.671901], // LOC005 Danau Bunga Kertas
          [-7.300500, 112.672600]  // LOC017 Toilet Gedung Rektorat
        ]
      }
    };
  }

  /**
   * Inisialisasi Scene Three.js, Kamera, Kontrol, dan Pencahayaan
   */
  init(containerId = 'free-map-3d-container') {
    this.containerId = containerId;
    this.container = document.getElementById(containerId);

    if (!this.container) {
      console.warn(`[Nesa3D] Container #${containerId} tidak ditemukan di DOM.`);
      return;
    }

    // Periksa ketersediaan library Three.js
    if (typeof THREE === 'undefined') {
      console.error('[Nesa3D] Three.js belum dimuat. Pastikan script Three.js diimpor di index.html.');
      this.showErrorUI('Pustaka Three.js belum terdeteksi. Silakan periksa koneksi internet atau muat ulang halaman.');
      return;
    }

    // Jika renderer sudah pernah dibuat, cukup reset ukuran & refresh
    if (this.renderer) {
      this.handleResize();
      return;
    }

    this.clock = new THREE.Clock();
    this.raycaster = new THREE.Raycaster();
    this.mouse = new THREE.Vector2();

    const width = this.container.clientWidth || window.innerWidth;
    const height = this.container.clientHeight || window.innerHeight;

    // 1. Scene
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0x6cb4e8); // Langit biru cerah alami
    this.scene.fog = new THREE.FogExp2(0x6cb4e8, 0.0018);

    // 2. Camera: Posisi isometrik alami melihat seluruh kawasan taman
    this.camera = new THREE.PerspectiveCamera(45, width / height, 0.1, 1000);
    this.camera.position.set(0, 85, 105);

    // 3. Renderer dengan antialias dan adaptasi DPR
    this.renderer = new THREE.WebGLRenderer({
      antialias: true,
      alpha: false,
      powerPreference: 'high-performance'
    });
    this.renderer.setSize(width, height);
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.15;
    this.renderer.outputEncoding = THREE.sRGBEncoding;

    // Bersihkan container dari konten lama dan masukkan kanvas renderer
    this.container.innerHTML = '';
    this.container.appendChild(this.renderer.domElement);

    // 4. OrbitControls
    if (typeof THREE.OrbitControls !== 'undefined') {
      this.controls = new THREE.OrbitControls(this.camera, this.renderer.domElement);
      this.controls.enableDamping = true;
      this.controls.dampingFactor = 0.06;
      this.controls.screenSpacePanning = true;
      this.controls.minDistance = 15;
      this.controls.maxDistance = 240;
      this.controls.maxPolarAngle = Math.PI / 2 - 0.04; // Batasi kamera agar tidak masuk ke bawah tanah
      this.controls.target.set(0, 2, 0);
      this.controls.update();
    } else {
      console.warn('[Nesa3D] OrbitControls tidak ditemukan. Navigasi mouse/sentuh terbatas.');
    }

    // 5. Pencahayaan (Lighting)
    this.setupLighting();

    // 6. Kelompok Objek (Groups)
    this.modelGroup = new THREE.Group();
    this.routeGroup = new THREE.Group();
    this.poiGroup = new THREE.Group();
    this.userGroup = new THREE.Group();
    this.sensorGroup = new THREE.Group();
    this.weatherGroup = new THREE.Group();

    this.scene.add(this.modelGroup);
    this.scene.add(this.routeGroup);
    this.scene.add(this.poiGroup);
    this.scene.add(this.userGroup);
    this.scene.add(this.sensorGroup);
    this.scene.add(this.weatherGroup);

    // 6b. Buat penanda lokasi GPS pengguna 3D (Live User Radar Beacon)
    this.initUserBeacon();
    if (window.nesaMap && window.nesaMap.userCoordinates) {
      this.updateUserLocation(window.nesaMap.userCoordinates[0], window.nesaMap.userCoordinates[1]);
    }

    // 6c. Siapkan awan 3D, bintang malam, & siklus langit WIB + koneksi realtime hutan
    this.cloudGroup = new THREE.Group();
    this.scene.add(this.cloudGroup);
    this._initClouds();
    this._initStars();

    this.sensorGroup.visible = this.showEnvVisualization;
    const envToApply = this.pendingEnvData || (window.nesaApp && window.nesaApp.latestEnvData);
    if (envToApply) {
      this.pendingEnvData = envToApply;
      this.applyEnvironment(envToApply);
    } else {
      this._applyWIBAndWeatherAtmosphere(null);
    }

    // 7. Event Listeners (Resize & Interaksi)
    this.setupEvents();

    // 8. Muat model GLB 3D
    this.loadModel();

    // 9. Aktifkan render loop & sinkronisasi sejak pembukaan pertama (anti-stuck)
    this.isActive = true;
    this.handleResize();
    this.syncFrom2DMap();
    this.startAnimationLoop();
  }

  /**
   * Konfigurasi sistem pencahayaan taman agar seluruh kontur dan pohon terlihat natural
   */
  setupLighting() {
    // Ambient Light lembut
    this.ambientLight = new THREE.AmbientLight(0xffffff, 0.55);
    this.scene.add(this.ambientLight);

    // Hemisphere Light (Cahaya kubah langit sage hangat & pantulan bawah tanah forest)
    this.hemiLight = new THREE.HemisphereLight(0xe8f2ea, 0x1e3025, 0.7);
    this.hemiLight.position.set(0, 100, 0);
    this.scene.add(this.hemiLight);

    // Directional Sunlight (Cahaya matahari sudut tinggi)
    this.sunLight = new THREE.DirectionalLight(0xfffaec, 1.1);
    this.sunLight.position.set(65, 110, 50);
    this.scene.add(this.sunLight);

    // Secondary fill light untuk sisi bayangan
    this.fillLight = new THREE.DirectionalLight(0xbad4c5, 0.4);
    this.fillLight.position.set(-65, 60, -50);
    this.scene.add(this.fillLight);
  }

  /**
   * Menampilkan UI Loading di atas kanvas 3D
   */
  showLoadingUI(message = 'Memuat Model 3D Taman UNESA...') {
    let loaderEl = this.container.querySelector('.map3d-loading-overlay');
    if (!loaderEl) {
      loaderEl = document.createElement('div');
      loaderEl.className = 'map3d-loading-overlay';
      this.container.appendChild(loaderEl);
    }
    loaderEl.innerHTML = `
      <div class="map3d-spinner-box">
        <div class="map3d-spinner"></div>
        <p class="map3d-loading-text">${message}</p>
        <span class="map3d-loading-sub">Three.js Digital Twin Engine</span>
      </div>
    `;
    loaderEl.style.display = 'flex';
  }

  /**
   * Menyembunyikan UI Loading
   */
  hideLoadingUI() {
    const loaderEl = this.container.querySelector('.map3d-loading-overlay');
    if (loaderEl) {
      loaderEl.style.display = 'none';
    }
  }

  /**
   * Menampilkan UI Pesan Error jika file gagal dimuat
   */
  showErrorUI(errorMessage) {
    let errorEl = this.container.querySelector('.map3d-error-overlay');
    if (!errorEl) {
      errorEl = document.createElement('div');
      errorEl.className = 'map3d-error-overlay';
      this.container.appendChild(errorEl);
    }
    errorEl.innerHTML = `
      <div class="map3d-error-box">
        <div class="map3d-error-icon">⚠️</div>
        <h4>Gagal Memuat Model 3D</h4>
        <p class="map3d-error-desc">${errorMessage}</p>
        <div class="map3d-error-actions">
          <button class="map3d-retry-btn" onclick="window.nesa3DMap.loadModel()">
            🔄 Coba Muat Ulang
          </button>
          <button class="map3d-fallback-btn" onclick="window.nesaApp && window.nesaApp.setMapViewMode('2d')">
            📍 Kembali ke Peta 2D
          </button>
        </div>
      </div>
    `;
    errorEl.style.display = 'flex';
  }

  /**
   * Memuat file model 3D (map baru.glb) dengan GLTFLoader
   */
  loadModel() {
    if (typeof THREE.GLTFLoader === 'undefined') {
      console.error('[Nesa3D] GLTFLoader belum tersedia.');
      this.showErrorUI('GLTFLoader belum tersedia. Pastikan script GLTFLoader telah dimuat.');
      return;
    }

    if (this.isLoading) return;
    this.isLoading = true;
    this.loadError = null;

    // Bersihkan error overlay lama jika ada
    const errEl = this.container.querySelector('.map3d-error-overlay');
    if (errEl) errEl.style.display = 'none';

    this.showLoadingUI('Memuat Model Digital Twin Taman...');

    const loader = new THREE.GLTFLoader();

    // Path asset sebenarnya di dalam project website (cache-busted untuk asset 3D terbaru)
    const assetPath = 'assets/map%20baru.glb?v=2.2.0';
    const fallbackPath = 'assets/map baru.glb?v=2.2.0';

    const loadAttempt = (path) => {
      loader.load(
        path,
        (gltf) => {
          this.isLoading = false;
          this.isLoaded = true;
          this.hideLoadingUI();

          // Bersihkan model lama jika ada
          while (this.modelGroup.children.length > 0) {
            this.modelGroup.remove(this.modelGroup.children[0]);
          }

          this.model = gltf.scene;

          // Hitung Bounding Box untuk memastikan posisi dan orientasi optimal
          const box = new THREE.Box3().setFromObject(this.model);
          const size = box.getSize(new THREE.Vector3());
          const center = box.getCenter(new THREE.Vector3());

          // Posisikan pusat model tepat di titik tengah origin (0, 0, 0)
          this.model.position.x = -center.x;
          this.model.position.y = -box.min.y; // Letakkan dasar tanah di Y = 0
          this.model.position.z = -center.z;

          // Tingkatkan material dan ketajaman permukaan + deteksi objek hewan untuk animasi gerak tipis
          this.animatedAnimals = [];
          const animalPattern = /^(rusa|bebek|angsa|ayam|merak)\d/i;
          this.model.traverse((child) => {
            if (child.name && animalPattern.test(child.name)) {
              const lower = child.name.toLowerCase();
              const isWater = lower.startsWith('bebek') || lower.startsWith('angsa');
              this.animatedAnimals.push({
                obj: child,
                kind: isWater ? 'water' : 'land',
                basePos: child.position.clone(),
                baseRotY: child.rotation.y,
                phase: Math.random() * Math.PI * 2,
                speed: isWater ? (0.45 + Math.random() * 0.25) : (0.55 + Math.random() * 0.35),
                radius: isWater ? 0.35 : 0.24
              });
            }
            if (child.isMesh) {
              child.castShadow = true;
              child.receiveShadow = true;
              if (child.material) {
                child.material.roughness = Math.max(child.material.roughness || 0.6, 0.45);
              }
            }
          });
          console.log(`[Nesa3D] Terdeteksi ${this.animatedAnimals.length} objek hewan untuk animasi halus.`);

          this.modelGroup.add(this.model);

          // Pasang marker POI 3D (tersembunyi secara default sampai dipilih)
          this.renderPOIMarkers();

          console.log(`[Nesa3D] Model 3D berhasil dimuat. Dimensi: X=${size.x.toFixed(1)}, Y=${size.y.toFixed(1)}, Z=${size.z.toFixed(1)}`);

          // Render satu frame pertama
          if (this.renderer && this.scene && this.camera) {
            this.renderer.render(this.scene, this.camera);
          }
        },
        (xhr) => {
          if (xhr.lengthComputable && xhr.total > 0) {
            const percent = Math.round((xhr.loaded / xhr.total) * 100);
            this.showLoadingUI(`Memuat Model 3D Taman UNESA (${percent}%)...`);
          }
        },
        (error) => {
          console.warn(`[Nesa3D] Gagal memuat dari ${path}:`, error);
          if (path === assetPath && path !== fallbackPath) {
            console.log(`[Nesa3D] Mencoba jalur fallback: ${fallbackPath}`);
            loadAttempt(fallbackPath);
          } else {
            this.isLoading = false;
            this.loadError = error;
            this.hideLoadingUI();
            this.showErrorUI('Gagal memuat file "map baru.glb". Pastikan file model 3D tersedia di folder "assets/".');
          }
        }
      );
    };

    loadAttempt(assetPath);
  }

  /**
   * Menampilkan marker POI 3D berupa pin terapung langsung dari dataset resmi (NESA_DATA.spots)
   */
  renderPOIMarkers() {
    while (this.poiGroup.children.length > 0) {
      this.poiGroup.remove(this.poiGroup.children[0]);
    }
    this.poiSprites = [];

    const spots = (typeof NESA_DATA !== 'undefined' && Array.isArray(NESA_DATA.spots))
      ? NESA_DATA.spots
      : [];

    spots.forEach((spot) => {
      const pos3D = this.gpsTo3D(spot.lat, spot.lng);
      const pinObj = this.createFloatingPin(spot.name, spot.icon || '📍', spot.category || 'wisata');
      pinObj.position.set(pos3D[0], pos3D[1] + 3.2, pos3D[2]);
      pinObj.userData = { id: spot.id, ...spot, pos: pos3D };
      pinObj.visible = false; // Default tersembunyi agar peta 3D bersih; muncul saat dipilih

      this.poiGroup.add(pinObj);
      this.poiSprites.push(pinObj);
    });
  }

  /**
   * Tampilkan HANYA satu label POI 3D yang dipilih dari sidebar / pencarian
   */
  showSinglePOIMarker(spotIdOrName) {
    if (!this.poiSprites || this.poiSprites.length === 0) return;
    const key = String(spotIdOrName || '').trim().toLowerCase();
    let matched = null;

    this.poiSprites.forEach((pin) => {
      const idMatch = pin.userData?.id && String(pin.userData.id).toLowerCase() === key;
      const nameMatch = pin.userData?.name && String(pin.userData.name).toLowerCase() === key;
      const isMatch = Boolean(idMatch || nameMatch);
      pin.visible = isMatch;
      if (isMatch) matched = pin;
    });

    if (matched && this.controls && this.camera) {
      const p = matched.position;
      this.controls.target.set(p.x, 2, p.z);
      this.controls.update();
    }
  }

  /**
   * Sembunyikan semua label POI 3D (kembalikan tampilan bersih)
   */
  hideAllPOIMarkers() {
    if (!this.poiSprites) return;
    this.poiSprites.forEach((pin) => {
      pin.visible = false;
    });
  }

  /**
   * Membuat 3D Billboard Pin dengan ikon & label nama yang selalu menghadap kamera
   */
  createFloatingPin(title, iconSymbol, category) {
    const group = new THREE.Group();

    // Canvas untuk menggambar pin badge bernuansa safari/forest
    const canvas = document.createElement('canvas');
    canvas.width = 256;
    canvas.height = 128;
    const ctx = canvas.getContext('2d');

    // Warna tema
    let bgColor = '#1E3B2F'; // Dark Forest
    if (category === 'musholla') bgColor = '#1E3B2F';
    else if (category === 'parkiran') bgColor = '#7F8C6A'; // Sage
    else if (category === 'danau') bgColor = '#186391'; // Danau biru
    else if (category === 'gerbang') bgColor = '#8B5E3C'; // Warm brown

    // Gambar rounded pill background
    ctx.fillStyle = bgColor;
    ctx.shadowColor = 'rgba(0,0,0,0.45)';
    ctx.shadowBlur = 12;
    ctx.shadowOffsetY = 6;
    this.roundRect(ctx, 16, 16, 224, 76, 38);
    ctx.fill();

    // Border emas halus
    ctx.lineWidth = 4;
    ctx.strokeStyle = '#C8B48A';
    ctx.stroke();

    // Icon & Label
    ctx.shadowColor = 'transparent';
    ctx.font = '32px sans-serif';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(iconSymbol, 32, 54);

    ctx.font = 'bold 20px "Plus Jakarta Sans", sans-serif';
    ctx.fillStyle = '#F5F0E6';
    const cleanTitle = title.length > 13 ? title.substring(0, 12) + '..' : title;
    ctx.fillText(cleanTitle, 76, 54);

    // Segitiga penunjuk ke bawah
    ctx.fillStyle = bgColor;
    ctx.beginPath();
    ctx.moveTo(116, 92);
    ctx.lineTo(140, 92);
    ctx.lineTo(128, 112);
    ctx.closePath();
    ctx.fill();

    const texture = new THREE.CanvasTexture(canvas);
    texture.minFilter = THREE.LinearFilter;

    const spriteMaterial = new THREE.SpriteMaterial({
      map: texture,
      transparent: true,
      depthTest: false
    });

    const sprite = new THREE.Sprite(spriteMaterial);
    sprite.scale.set(5.8, 2.9, 1);
    group.add(sprite);

    // Tiang vertikal transparan penunjuk tanah
    const poleGeo = new THREE.CylinderGeometry(0.06, 0.06, 3.0, 8);
    const poleMat = new THREE.MeshBasicMaterial({ color: 0xC8B48A, transparent: true, opacity: 0.75 });
    const pole = new THREE.Mesh(poleGeo, poleMat);
    pole.position.y = -1.6;
    group.add(pole);

    // Titik tumpu di tanah
    const dotGeo = new THREE.RingGeometry(0.1, 0.55, 16);
    const dotMat = new THREE.MeshBasicMaterial({ color: 0xC8B48A, side: THREE.DoubleSide });
    const dot = new THREE.Mesh(dotGeo, dotMat);
    dot.rotation.x = -Math.PI / 2;
    dot.position.y = -3.1;
    group.add(dot);

    return group;
  }

  /**
   * Helper utility gambar rounded rectangle di canvas 2D
   */
  roundRect(ctx, x, y, width, height, radius) {
    ctx.beginPath();
    ctx.moveTo(x + radius, y);
    ctx.lineTo(x + width - radius, y);
    ctx.quadraticCurveTo(x + width, y, x + width, y + radius);
    ctx.lineTo(x + width, y + height - radius);
    ctx.quadraticCurveTo(x + width, y + height, x + width - radius, y + height);
    ctx.lineTo(x + radius, y + height);
    ctx.quadraticCurveTo(x, y + height, x, y + height - radius);
    ctx.lineTo(x, y + radius);
    ctx.quadraticCurveTo(x, y, x + radius, y);
    ctx.closePath();
  }

  /**
   * Menggambar jalur navigasi (Penunjuk Jalan) 3D di atas permukaan model taman
   * @param {Array<Array<number>>} points Array koordinat [[x, y, z], ...]
   * @param {string} routeName Nama rute / destinasi
   */
  drawRoute(points, routeName = 'Rute Navigasi Taman') {
    if (!points || points.length < 2) return;

    this.clearRoute();
    this.activeRoute = { name: routeName, points: points };

    // 1. Bangun CurvePath berbasis LineCurve3 dengan bevel sudut kecil agar tidak melebar menabrak bangunan
    const routeY = 2.34;
    const vectors = points.map(p => new THREE.Vector3(p[0], (p[1] !== undefined ? p[1] : routeY) + 0.25, p[2]));
    const curve = this._buildSafeCurvePath(vectors);

    // 2. Buat geometri tabung (TubeGeometry) yang presisi di atas permukaan jalan
    const segments = Math.max(vectors.length * 6, 40);
    const tubeGeometry = new THREE.TubeGeometry(curve, segments, 0.30, 8, false);

    // Material garis penunjuk jalan dengan nuansa cerah (Emerald Glowing & Gold Accent)
    const tubeMaterial = new THREE.MeshStandardMaterial({
      color: 0x22c55e,        // Emerald luminous
      emissive: 0x15803d,     // Pendaran hijau neon
      emissiveIntensity: 0.85,
      roughness: 0.2,
      metalness: 0.1
    });

    this.routeTubeMesh = new THREE.Mesh(tubeGeometry, tubeMaterial);
    this.routeGroup.add(this.routeTubeMesh);

    // 3. Titik-titik waypoint (Waypoint spheres) sepanjang rute
    const wayGeo = new THREE.SphereGeometry(0.65, 12, 12);
    const wayMat = new THREE.MeshStandardMaterial({
      color: 0xffd166,        // Kuning emas penanda
      emissive: 0xd97706,
      emissiveIntensity: 0.8
    });

    let lastSpherePt = null;
    points.forEach((pt, idx) => {
      if (idx !== 0 && idx !== points.length - 1 && lastSpherePt) {
        if (Math.hypot(pt[0] - lastSpherePt[0], pt[2] - lastSpherePt[2]) < 6) {
          return;
        }
      }
      const sphere = new THREE.Mesh(wayGeo, wayMat);
      sphere.position.set(pt[0], (pt[1] !== undefined ? pt[1] : 2.35) + 0.3, pt[2]);
      this.routeGroup.add(sphere);
      lastSpherePt = pt;
    });

    // 4. Pin Destinasi Akhir yang berdenyut (Pulsing Pin)
    const endPoint = points[points.length - 1];
    this.createDestinationPin(endPoint[0], (endPoint[1] !== undefined ? endPoint[1] : 2.35) + 0.4, endPoint[2], routeName);

    // 5. Partikel pulsa animasi berjalan di sepanjang rute
    this.createAnimatedPulses(curve);

    // Arahkan kamera dengan mulus agar mencakup rute navigasi
    this.focusOnPoints(points);
  }

  /**
   * Membuat pin destinasi akhir dengan efek ring berdenyut
   */
  createDestinationPin(x, y, z, title) {
    const pinGroup = new THREE.Group();
    pinGroup.position.set(x, y, z);

    // Diamond / Kerucut terbalik
    const coneGeo = new THREE.ConeGeometry(1.2, 2.5, 6);
    coneGeo.rotateX(Math.PI);
    const coneMat = new THREE.MeshStandardMaterial({
      color: 0xef4444, // Merah destinasi terang
      emissive: 0xb91c1c,
      emissiveIntensity: 0.8
    });
    const cone = new THREE.Mesh(coneGeo, coneMat);
    cone.position.y = 3.5;
    pinGroup.add(cone);

    // Bola puncak
    const topSphere = new THREE.Mesh(
      new THREE.SphereGeometry(0.6, 12, 12),
      new THREE.MeshStandardMaterial({ color: 0xffffff, emissive: 0xffffff, emissiveIntensity: 0.6 })
    );
    topSphere.position.y = 4.8;
    pinGroup.add(topSphere);

    // Cincin dasar di tanah (Pulsing ring)
    const ringGeo = new THREE.RingGeometry(0.8, 1.4, 24);
    const ringMat = new THREE.MeshBasicMaterial({
      color: 0xef4444,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0.8
    });
    const ring = new THREE.Mesh(ringGeo, ringMat);
    ring.rotation.x = -Math.PI / 2;
    ring.position.y = 0.1;
    pinGroup.add(ring);

    this.destPinMesh = { group: pinGroup, ring: ring, cone: cone };
    this.routeGroup.add(pinGroup);
  }

  /**
   * Membuat bola-bola pulsa cahaya yang bergerak mengalir menyusuri jalur
   */
  createAnimatedPulses(curve) {
    this.routePulseMeshes = [];
    const pulseCount = 5;
    const pulseGeo = new THREE.SphereGeometry(0.55, 10, 10);
    const pulseMat = new THREE.MeshBasicMaterial({
      color: 0xffffff,
      transparent: true,
      opacity: 0.95
    });

    for (let i = 0; i < pulseCount; i++) {
      const mesh = new THREE.Mesh(pulseGeo, pulseMat);
      this.routeGroup.add(mesh);
      this.routePulseMeshes.push({
        mesh: mesh,
        curve: curve,
        progress: i / pulseCount
      });
    }
  }

  /**
   * Menghapus seluruh elemen rute navigasi dari scene 3D
   */
  clearRoute() {
    while (this.routeGroup.children.length > 0) {
      const obj = this.routeGroup.children[0];
      if (obj.geometry) obj.geometry.dispose();
      this.routeGroup.remove(obj);
    }
    this.routeTubeMesh = null;
    this.routePulseMeshes = [];
    this.destPinMesh = null;
    this.activeRoute = null;
  }

  /**
   * Pilih salah satu rute taman bawaan (Preset Scenic Routes berbasis koordinat GPS dataset)
   */
  setScenicRoute(key) {
    const route = this.scenicRoutesGPS[key];
    if (!route || !route.gpsPoints) return;
    // Gunakan A* jaringan jalan OSM (walkable_network.json) antar titik scenic agar menyusuri jalan setapak asli
    if (window.nesaMap && typeof window.nesaMap.findWalkablePath === 'function' && window.nesaMap.walkNodes) {
      const fullWaypoints = [];
      for (let i = 0; i < route.gpsPoints.length - 1; i++) {
        const a = { lat: route.gpsPoints[i][0], lng: route.gpsPoints[i][1] };
        const b = { lat: route.gpsPoints[i + 1][0], lng: route.gpsPoints[i + 1][1] };
        const seg = window.nesaMap.findWalkablePath(a, b);
        if (seg && seg.length > 1) {
          seg.forEach((pt, idx) => {
            if (i > 0 && idx === 0) return;
            fullWaypoints.push([pt.lat, pt.lng]);
          });
        } else {
          if (i === 0) fullWaypoints.push([a.lat, a.lng]);
          fullWaypoints.push([b.lat, b.lng]);
        }
      }
      if (fullWaypoints.length >= 2) {
        this.drawRouteFromGPS(fullWaypoints, route.name, true);
        return;
      }
    }
    this.drawRouteFromGPS(route.gpsPoints, route.name, false);
  }

  /**
   * Mengonversi koordinat GPS 2D (lat, lng) ke ruang koordinat model 3D (x, y, z)
   * Terkalibrasi presisi dengan mesh jalan & danau 3d maps.glb (MSE 0.077 unit)
   */
  gpsTo3D(lat, lng) {
    const centerLat = -7.30066;
    const centerLng = 112.67123;

    const scaleX = 13600;
    const scaleZ = 13900;

    let x = (lng - centerLng) * scaleX;
    let z = -(lat - centerLat) * scaleZ;

    // Batasi dalam rentang model agar tidak keluar dari visual taman
    x = Math.max(-75, Math.min(75, x));
    z = Math.max(-75, Math.min(75, z));

    return [x, 2.35, z];
  }

  /**
   * Menggambar rute berdasarkan array koordinat GPS [lat, lng].
   * Jika follow2D=true (berasal dari activeRoute.waypoints peta 2D), rute 3D mengikuti
   * jalur 2D secara 1:1 agar tidak pernah berbeda arah dari peta 2D.
   */
  drawRouteFromGPS(gpsPoints, destinationName = 'Destinasi Terpilih', follow2D = false) {
    if (!gpsPoints || gpsPoints.length < 2) return;

    const points3D = gpsPoints.map(pt => {
      const lat = Array.isArray(pt) ? pt[0] : pt.lat;
      const lng = Array.isArray(pt) ? pt[1] : pt.lng;
      return this.gpsTo3D(lat, lng);
    });

    const roadNav = window.nesaRoadNav;
    if (follow2D) {
      if (roadNav) {
        if (roadNav.isReady) {
          this.drawRoute(roadNav.conformRouteToObstacles(points3D, 2.34), destinationName);
        } else {
          roadNav.load().then((ok) => {
            this.drawRoute(ok ? roadNav.conformRouteToObstacles(points3D, 2.34) : points3D, destinationName);
          });
        }
      } else {
        this.drawRoute(points3D, destinationName);
      }
      return;
    }

    if (roadNav) {
      if (roadNav.isReady) {
        const roadPath = roadNav.findMultiStopPath(points3D, 2.34);
        if (roadPath) {
          this.drawRoute(roadPath, destinationName);
          return;
        }
        console.warn('[Nesa3D] Pathfinding jalan 3D gagal, fallback ke titik GPS.');
      } else {
        roadNav.load().then((ok) => {
          const roadPath = ok ? roadNav.findMultiStopPath(points3D, 2.34) : null;
          this.drawRoute(roadPath || points3D, destinationName);
        });
        return;
      }
    }

    this.drawRoute(points3D, destinationName);
  }

  /**
   * Membangun CurvePath dari segmen lurus dengan bevel sudut ketat (0.25 unit)
   * agar garis rute tidak melebar/memotong sudut bangunan saat berbelok.
   */
  _buildSafeCurvePath(vectors) {
    const path = new THREE.CurvePath();
    if (vectors.length < 2) return path;
    if (vectors.length === 2) {
      path.add(new THREE.LineCurve3(vectors[0], vectors[1]));
      return path;
    }

    const beveled = [vectors[0]];
    const cornerOffset = 0.25;
    for (let i = 1; i < vectors.length - 1; i++) {
      const prev = vectors[i - 1];
      const curr = vectors[i];
      const next = vectors[i + 1];
      const d1 = curr.distanceTo(prev);
      const d2 = next.distanceTo(curr);
      if (d1 > cornerOffset * 2.5 && d2 > cornerOffset * 2.5) {
        const pIn = curr.clone().lerp(prev, cornerOffset / d1);
        const pOut = curr.clone().lerp(next, cornerOffset / d2);
        beveled.push(pIn, pOut);
      } else {
        beveled.push(curr);
      }
    }
    beveled.push(vectors[vectors.length - 1]);

    for (let i = 0; i < beveled.length - 1; i++) {
      if (beveled[i].distanceToSquared(beveled[i + 1]) > 1e-6) {
        path.add(new THREE.LineCurve3(beveled[i], beveled[i + 1]));
      }
    }
    return path;
  }

  /**
   * Arahkan kamera dan kontrol ke sekumpulan titik agar tampak terpusat
   */
  focusOnPoints(points) {
    if (!this.controls || !points || points.length === 0) return;

    let avgX = 0, avgZ = 0;
    points.forEach(p => {
      avgX += p[0];
      avgZ += p[2];
    });
    avgX /= points.length;
    avgZ /= points.length;

    // Animasi pergeseran target controls secara halus
    this.controls.target.set(avgX, 2, avgZ);
    this.controls.update();
  }

  /**
   * Reset posisi kamera ke sudut pandang bird's eye default
   */
  resetView() {
    if (!this.camera || !this.controls) return;
    this.camera.position.set(0, 85, 105);
    this.controls.target.set(0, 2, 0);
    this.controls.update();
  }

  /**
   * Inisialisasi penanda lokasi pengguna 3D (Live GPS User Beacon)
   */
  initUserBeacon() {
    if (!this.userGroup) return;
    while (this.userGroup.children.length > 0) {
      this.userGroup.remove(this.userGroup.children[0]);
    }

    const beaconGroup = new THREE.Group();

    // Titik inti pengguna (Biru GPS terang dengan ring putih)
    const coreGeo = new THREE.SphereGeometry(1.1, 16, 16);
    const coreMat = new THREE.MeshStandardMaterial({
      color: 0x3b82f6,
      emissive: 0x1d4ed8,
      emissiveIntensity: 0.9,
      roughness: 0.2
    });
    const core = new THREE.Mesh(coreGeo, coreMat);
    core.position.y = 1.2;
    beaconGroup.add(core);

    // Lingkaran radar berdenyut di permukaan tanah
    const pulseGeo = new THREE.RingGeometry(1.2, 2.2, 24);
    const pulseMat = new THREE.MeshBasicMaterial({
      color: 0x60a5fa,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0.65
    });
    const pulseRing = new THREE.Mesh(pulseGeo, pulseMat);
    pulseRing.rotation.x = -Math.PI / 2;
    pulseRing.position.y = 0.15;
    beaconGroup.add(pulseRing);

    this.userBeacon = { group: beaconGroup, core, ring: pulseRing };
    this.userGroup.add(beaconGroup);
  }

  /**
   * Memperbarui posisi penanda pengguna 3D berdasarkan koordinat GPS real-time
   */
  updateUserLocation(lat, lng) {
    if (!this.userBeacon || !this.userBeacon.group) return;
    const pos3D = this.gpsTo3D(lat, lng);
    this.userBeacon.group.position.set(pos3D[0], pos3D[1], pos3D[2]);
  }

  /**
   * Memfokuskan kamera 3D ke posisi GPS pengguna saat ini
   */
  focusOnUser() {
    if (!this.controls || !this.userBeacon || !this.userBeacon.group) return;
    const p = this.userBeacon.group.position;
    this.controls.target.set(p.x, 2, p.z);
    if (this.camera) {
      this.camera.position.set(p.x, 55, p.z + 65);
    }
    this.controls.update();
  }

  /**
   * Setup Event Listener (Resize jendela & sentuhan/klik POI)
   */
  setupEvents() {
    window.addEventListener('resize', () => this.handleResize());

    // Gunakan ResizeObserver pada container agar selalu presisi jika layout bergeser
    if (window.ResizeObserver && this.container) {
      const ro = new ResizeObserver(() => {
        this.handleResize();
      });
      ro.observe(this.container);
    }

    // Event klik pada kanvas untuk mendeteksi klik pin landmark 3D
    if (this.renderer && this.renderer.domElement) {
      this.renderer.domElement.addEventListener('click', (e) => this.onCanvasClick(e));
    }
  }

  /**
   * Penanganan klik raycasting pada marker landmark 3D
   */
  onCanvasClick(event) {
    if (!this.camera || !this.poiSprites || this.poiSprites.length === 0) return;

    const rect = this.renderer.domElement.getBoundingClientRect();
    this.mouse.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
    this.mouse.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;

    this.raycaster.setFromCamera(this.mouse, this.camera);

    // Cek klik pada Beacon Sensor USSC UNESA terlebih dahulu
    if (this.sensorGroup && this.sensorGroup.children.length > 0) {
      const sensorHits = this.raycaster.intersectObjects(this.sensorGroup.children, true);
      if (sensorHits.length > 0) {
        if (window.nesaApp && typeof window.nesaApp.openEnvironmentPanel === 'function') {
          window.nesaApp.openEnvironmentPanel();
        }
        return;
      }
    }

    const intersects = this.raycaster.intersectObjects(this.poiGroup.children, true);

    if (intersects.length > 0) {
      // Cari objek root pin yang memiliki userData
      let obj = intersects[0].object;
      while (obj && !obj.userData?.id && obj.parent) {
        obj = obj.parent;
      }

      if (obj && obj.userData?.id) {
        const poi = obj.userData;
        console.log(`[Nesa3D] Marker diklik: ${poi.name}`);

        // Arahkan rute dari posisi GPS pengguna (atau Tugu Taman) ke landmark tersebut
        if (window.nesaApp && typeof window.nesaApp.routeToPoint === 'function' && poi.lat && poi.lng) {
          window.nesaApp.routeToPoint(poi.lat, poi.lng, poi.name, false);
        } else {
          const targetPoint = [poi.pos[0], poi.pos[1], poi.pos[2]];
          const startPoint = (this.userBeacon && this.userBeacon.group)
            ? [this.userBeacon.group.position.x, 2.35, this.userBeacon.group.position.z]
            : [-3.0, 2.35, 0.6];
          this.drawRoute([startPoint, targetPoint], poi.name);
          if (window.nesaApp && typeof window.nesaApp.showActiveNavCard === 'function') {
            window.nesaApp.showActiveNavCard(poi.name, 'Rute 3D Aktif');
          }
        }
      }
    }
  }

  /**
   * Menyesuaikan ukuran kanvas saat jendela / container berubah ukuran
   */
  handleResize() {
    if (!this.container || !this.renderer || !this.camera) return;

    const width = this.container.clientWidth;
    const height = this.container.clientHeight;

    if (width === 0 || height === 0) return;

    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();

    this.renderer.setSize(width, height);
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  }

  /**
   * Memindahkan kanvas renderer 3D ke container mode tertentu (Eksplorasi / Berpetualang / Jogging)
   * tanpa memuat ulang model GLB maupun membuat konteks WebGL baru.
   */
  attachTo(containerId) {
    const target = document.getElementById(containerId);
    if (!target) {
      console.warn(`[Nesa3D] Container #${containerId} tidak ditemukan.`);
      return;
    }

    if (!this.renderer) {
      this.init(containerId);
      return;
    }

    if (this.container && this.container !== target) {
      this.container.style.display = 'none';
    }

    this.containerId = containerId;
    this.container = target;
    this.container.style.display = 'block';

    if (this.renderer.domElement.parentNode !== this.container) {
      this.container.appendChild(this.renderer.domElement);
    }

    this.isActive = true;
    this.handleResize();
    if (!this.isLoaded && !this.isLoading) {
      this.loadModel();
    }
    this.startAnimationLoop();
  }

  /**
   * Menampilkan tampilan 3D dan memulai render loop
   */
  show() {
    if (!this.container) {
      this.init(this.containerId);
      return;
    }

    if (this.container) {
      this.container.style.display = 'block';
    }

    this.isActive = true;
    this.handleResize();

    // Pastikan model sudah mulai dimuat
    if (!this.isLoaded && !this.isLoading) {
      this.loadModel();
    }

    // Sinkronkan rute aktif dari peta 2D jika ada
    this.syncFrom2DMap();

    // Mulai animasi loop
    this.startAnimationLoop();
  }

  /**
   * Menyembunyikan tampilan 3D dan menghentikan render loop demi efisiensi baterai/CPU
   */
  hide() {
    this.isActive = false;
    this.stopAnimationLoop();

    if (this.container) {
      this.container.style.display = 'none';
    }
  }

  /**
   * Sinkronisasi rute aktif & posisi GPS dari instance peta 2D (Leaflet) ke 3D
   */
  syncFrom2DMap() {
    if (!window.nesaMap) return;

    // 1. Sinkronisasi posisi GPS pengguna saat ini
    if (window.nesaMap.userCoordinates && Array.isArray(window.nesaMap.userCoordinates)) {
      this.updateUserLocation(window.nesaMap.userCoordinates[0], window.nesaMap.userCoordinates[1]);
    }

    // 2. Jika di Leaflet 2D ada rute aktif yang sedang dipandu
    const route = window.nesaMap.activeRoute;
    if (route) {
      const destName = route.destinationName || 'Rute Navigasi Aktif';
      if (Array.isArray(route.waypoints) && route.waypoints.length > 1) {
        this.drawRouteFromGPS(route.waypoints, destName, true);
      } else if (route.start && route.end) {
        this.drawRouteFromGPS([route.start, route.end], destName, false);
      }
    }
  }

  /**
   * Memulai animation frame loop
   */
  startAnimationLoop() {
    if (this.animationId !== null) return;

    const animate = () => {
      if (!this.isActive) return;

      this.animationId = requestAnimationFrame(animate);

      const delta = this.clock ? this.clock.getDelta() : 0.016;
      const elapsed = this.clock ? this.clock.getElapsedTime() : 0;

      // 1. Update OrbitControls damping
      if (this.controls) {
        this.controls.update();
      }

      // 2. Animasi pulsa partikel mengalir di sepanjang rute navigasi
      if (this.routePulseMeshes && this.routePulseMeshes.length > 0) {
        this.routePulseMeshes.forEach(p => {
          p.progress = (p.progress + delta * 0.35) % 1.0;
          const pos = p.curve.getPointAt(p.progress);
          if (pos) {
            p.mesh.position.copy(pos);
            p.mesh.position.y += 0.2;
          }
        });
      }

      // 3. Animasi pin destinasi berputar & berdenyut lembut
      if (this.destPinMesh) {
        if (this.destPinMesh.cone) {
          this.destPinMesh.cone.rotation.y += delta * 1.5;
        }
        if (this.destPinMesh.ring) {
          const scale = 1.0 + Math.sin(elapsed * 4) * 0.25;
          this.destPinMesh.ring.scale.set(scale, scale, scale);
        }
      }

      // 3b. Animasi radar GPS pengguna berdenyut lembut
      if (this.userBeacon && this.userBeacon.ring) {
        const uScale = 1.0 + (Math.sin(elapsed * 3) + 1) * 0.45;
        this.userBeacon.ring.scale.set(uScale, uScale, uScale);
        this.userBeacon.ring.material.opacity = Math.max(0.15, 0.75 - (uScale - 1.0) * 0.6);
      }

      // 3c. Animasi Beacon Sensor IoT USSC UNESA
      if (this.sensorBeacon) {
        if (this.sensorBeacon.orb) {
          this.sensorBeacon.orb.rotation.y += delta * 1.2;
          this.sensorBeacon.orb.position.y = 7.2 + Math.sin(elapsed * 2.2) * 0.35;
        }
        if (this.sensorBeacon.ring) {
          const sScale = 1.0 + (Math.sin(elapsed * 2.5) + 1) * 0.5;
          this.sensorBeacon.ring.scale.set(sScale, sScale, sScale);
          this.sensorBeacon.ring.material.opacity = Math.max(0.12, 0.7 - (sScale - 1.0) * 0.5);
        }
      }

      // 3d. Animasi Partikel Hujan 3D saat hujan/gerimis
      if (this.rainParticles && this.rainParticles.visible) {
        const posAttr = this.rainParticles.geometry.attributes.position;
        const arr = posAttr.array;
        const fallSpeed = 48 * delta;
        for (let i = 1; i < arr.length; i += 3) {
          arr[i] -= fallSpeed;
          if (arr[i] < 0) {
            arr[i] = 65 + Math.random() * 15;
          }
        }
        posAttr.needsUpdate = true;
      }

      // 3e. Animasi Awan 3D melayang pelan melintasi langit UNESA
      if (this.clouds && this.clouds.length > 0) {
        this.clouds.forEach((c) => {
          if (!c.mesh.visible) return;
          c.mesh.position.x += c.speed * delta;
          if (c.mesh.position.x > 135) {
            c.mesh.position.x = -135;
          }
        });
      }

      // 3f. Animasi gerak tipis-tipis untuk objek hewan (rusa, bebek, angsa, ayam, merak)
      if (this.animatedAnimals && this.animatedAnimals.length > 0) {
        this.animatedAnimals.forEach((a) => {
          const t = elapsed * a.speed + a.phase;
          if (a.kind === 'water') {
            // Mengapung & berenang melingkar lembut di air
            a.obj.position.x = a.basePos.x + Math.sin(t) * a.radius;
            a.obj.position.z = a.basePos.z + Math.cos(t * 0.8) * a.radius;
            a.obj.position.y = a.basePos.y + Math.sin(elapsed * 2.2 + a.phase) * 0.05;
            a.obj.rotation.y = a.baseRotY + Math.sin(t * 0.7) * 0.35;
          } else {
            // Bergerak & menoleh pelan di area kandang/darat
            a.obj.position.x = a.basePos.x + Math.sin(t) * a.radius;
            a.obj.position.z = a.basePos.z + Math.sin(t * 0.65) * (a.radius * 0.7);
            a.obj.position.y = a.basePos.y + Math.abs(Math.sin(elapsed * 2.8 + a.phase)) * 0.035;
            a.obj.rotation.y = a.baseRotY + Math.sin(t * 0.9) * 0.28;
          }
        });
      }

      // 4. Render frame
      if (this.renderer && this.scene && this.camera) {
        this.renderer.render(this.scene, this.camera);
      }
    };

    this.animationId = requestAnimationFrame(animate);
  }

  /**
   * Menghentikan animation loop saat tampilan 3D tidak aktif
   */
  stopAnimationLoop() {
    if (this.animationId !== null) {
      cancelAnimationFrame(this.animationId);
      this.animationId = null;
    }
  }

  /**
   * Tampilkan / sembunyikan beacon label Sensor USSC di Map 3D (aktif saat pill ditekan)
   * Atmosfer awan, hujan, dan siklus WIB tetap aktif realtime di latar belakang.
   */
  setEnvironmentVisibility(visible) {
    this.showEnvVisualization = Boolean(visible);
    if (this.sensorGroup) {
      this.sensorGroup.visible = this.showEnvVisualization;
    }

    const envData = this.pendingEnvData || (window.nesaApp && window.nesaApp.latestEnvData);
    if (this.showEnvVisualization && envData) {
      this._updateSensorBeacon(envData);
    }
  }

  _getWIBHourFloat() {
    const now = new Date();
    const utcMs = now.getTime() + now.getTimezoneOffset() * 60000;
    const wibDate = new Date(utcMs + 7 * 3600000);
    return wibDate.getHours() + wibDate.getMinutes() / 60;
  }

  _initClouds() {
    if (!this.cloudGroup) return;
    this.clouds = [];
    const puffGeom = new THREE.SphereGeometry(1, 10, 8);
    const totalClouds = 14;

    for (let i = 0; i < totalClouds; i++) {
      const cloud = new THREE.Group();
      const mat = new THREE.MeshLambertMaterial({
        color: 0xffffff,
        transparent: true,
        opacity: 0.85
      });

      const puffCount = 3 + (i % 3);
      for (let p = 0; p < puffCount; p++) {
        const puff = new THREE.Mesh(puffGeom, mat);
        const radius = 2.6 + ((i + p) % 3) * 0.9;
        puff.scale.set(radius * 1.4, radius * 0.85, radius);
        puff.position.set((p - (puffCount - 1) / 2) * 3.1, (p % 2) * 0.8, ((p * 7) % 3 - 1) * 0.9);
        cloud.add(puff);
      }

      const startX = -125 + (i / totalClouds) * 250;
      const startY = 44 + (i % 4) * 5.5;
      const startZ = -95 + ((i * 37) % 190);
      cloud.position.set(startX, startY, startZ);

      this.cloudGroup.add(cloud);
      this.clouds.push({
        mesh: cloud,
        material: mat,
        speed: 1.2 + (i % 4) * 0.45,
        index: i
      });
    }
  }

  _initStars() {
    if (!this.weatherGroup) return;
    const count = 260;
    const positions = new Float32Array(count * 3);
    for (let i = 0; i < count; i++) {
      positions[i * 3] = (Math.random() - 0.5) * 320;
      positions[i * 3 + 1] = 65 + Math.random() * 80;
      positions[i * 3 + 2] = (Math.random() - 0.5) * 320;
    }
    const geom = new THREE.BufferGeometry();
    geom.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    const mat = new THREE.PointsMaterial({
      color: 0xf8fafc,
      size: 1.05,
      transparent: true,
      opacity: 0.75
    });
    this.starField = new THREE.Points(geom, mat);
    this.starField.visible = false;
    this.weatherGroup.add(this.starField);
  }

  /**
   * Terapkan siklus gelap-terang jam WIB + kondisi cuaca/awan/hujan realtime Hutan UNESA
   */
  _applyWIBAndWeatherAtmosphere(envData) {
    if (!this.scene) return;

    const hourWIB = this._getWIBHourFloat();
    const isNightWIB = hourWIB < 5.5 || hourWIB >= 18.0;
    const isDawnWIB = hourWIB >= 5.5 && hourWIB < 8.5;
    const isDuskWIB = hourWIB >= 15.5 && hourWIB < 18.0;

    const weatherCode = Number(envData?.weather?.code ?? 1);
    const rainMm = Number(envData?.precipitation?.rain_mm ?? 0);
    const rainIntensity = Number(envData?.unesa_sensors?.rain_intensity ?? 0);
    const tempC = Number(envData?.temperature?.current_c ?? 30);
    const cloudPct = Number(envData?.weather?.cloud_cover_pct ?? 40);
    const usAqi = Number(envData?.air_quality?.us_aqi ?? 50);

    const isRaining = weatherCode >= 51 || rainMm > 0.1 || rainIntensity > 0;
    const isCloudy = cloudPct >= 65 || weatherCode === 2 || weatherCode === 3 || weatherCode === 45 || weatherCode === 48;

    // Default: Siang WIB cerah (langit biru alami kontras dengan hutan & awan putih)
    let bgHex = 0x6cb4e8;
    let hemiSky = 0xdbeeff;
    let hemiGround = 0x263d2e;
    let hemiIntensity = 0.78;
    let fogDensity = 0.0018;
    let sunColor = 0xfff8e1;
    let sunIntensity = 1.18;
    let ambientIntensity = 0.58;
    let exposure = 1.12;
    let cloudColor = 0xffffff;
    let cloudOpacity = 0.9;

    // Posisi matahari mengikuti jam WIB (Timur -> Atas -> Barat)
    const dayProgress = Math.max(0, Math.min(1, (hourWIB - 5.5) / 12.5));
    const sunAngle = dayProgress * Math.PI;
    const sunX = Math.cos(sunAngle) * -95;
    const sunY = Math.max(22, Math.sin(sunAngle) * 115);

    if (isNightWIB) {
      bgHex = 0x0a1420;
      hemiSky = 0x3b5875;
      hemiGround = 0x0d171d;
      hemiIntensity = 0.45;
      fogDensity = 0.0032;
      sunColor = 0x8fb4dc;
      sunIntensity = 0.42;
      ambientIntensity = 0.36;
      exposure = 0.88;
      cloudColor = 0x3f546b;
      cloudOpacity = 0.55;
    } else if (isDawnWIB) {
      bgHex = 0x82c0eb;
      hemiSky = 0xfff0dc;
      fogDensity = 0.0022;
      sunColor = 0xffd29d;
      sunIntensity = 0.98;
      ambientIntensity = 0.54;
      exposure = 1.06;
      cloudColor = 0xfff5e8;
    } else if (isDuskWIB) {
      bgHex = 0x5c82ad;
      hemiSky = 0xffcfa8;
      fogDensity = 0.0025;
      sunColor = 0xffb074;
      sunIntensity = 0.94;
      ambientIntensity = 0.5;
      exposure = 1.04;
      cloudColor = 0xf5d6bc;
    } else if (tempC >= 33 && !isRaining) {
      bgHex = 0x6cb4e8;
      sunColor = 0xfff0c2;
      sunIntensity = 1.25;
      exposure = 1.15;
    }

    if (isRaining) {
      bgHex = isNightWIB ? 0x0c151c : 0x5c7588;
      fogDensity = 0.0042;
      sunIntensity = isNightWIB ? 0.35 : 0.65;
      ambientIntensity = isNightWIB ? 0.34 : 0.52;
      exposure = isNightWIB ? 0.85 : 0.96;
      cloudColor = isNightWIB ? 0x2e3f4f : 0x9aaab5;
      cloudOpacity = 0.92;
    } else if (isCloudy && !isNightWIB) {
      bgHex = 0x7da7c9;
      fogDensity = Math.max(fogDensity, 0.0026);
      sunIntensity *= 0.85;
      cloudColor = 0xe8eff5;
    }

    if (usAqi > 100 && !isNightWIB) {
      fogDensity = Math.max(fogDensity, 0.0034);
    }

    this.scene.background = new THREE.Color(bgHex);
    this.scene.fog = new THREE.FogExp2(bgHex, fogDensity);
    if (this.renderer) {
      this.renderer.toneMappingExposure = exposure;
    }
    if (this.hemiLight) {
      this.hemiLight.color.setHex(hemiSky);
      this.hemiLight.groundColor.setHex(hemiGround);
      this.hemiLight.intensity = hemiIntensity;
    }
    if (this.sunLight) {
      this.sunLight.color.setHex(sunColor);
      this.sunLight.intensity = sunIntensity;
      this.sunLight.position.set(sunX, sunY, 48);
    }
    if (this.ambientLight) {
      this.ambientLight.intensity = ambientIntensity;
    }

    // Bintang hanya tampil saat malam WIB dan tidak hujan lebat
    if (this.starField) {
      this.starField.visible = isNightWIB && !isRaining;
    }

    // Jumlah awan menyesuaikan cloud_cover_pct realtime dari Hutan UNESA
    if (this.clouds && this.clouds.length > 0) {
      const visibleCount = Math.max(2, Math.round((Math.min(100, Math.max(10, cloudPct)) / 100) * this.clouds.length));
      this.clouds.forEach((c, idx) => {
        c.mesh.visible = idx < visibleCount;
        c.material.color.setHex(cloudColor);
        c.material.opacity = cloudOpacity;
      });
    }

    this._setRainEffect(isRaining);
  }

  /**
   * Terapkan visualisasi kondisi realtime (suhu, hujan, awan, siklus WIB, AQI, sensor USSC) ke Scene 3D
   */
  applyEnvironment(envData) {
    if (!envData) return;
    this.pendingEnvData = envData;
    if (!this.scene) return;

    this._applyWIBAndWeatherAtmosphere(envData);
    if (this.showEnvVisualization) {
      this._updateSensorBeacon(envData);
    }
  }

  _setRainEffect(enabled) {
    if (!this.weatherGroup) return;

    if (!this.rainParticles && enabled) {
      const count = 900;
      const positions = new Float32Array(count * 3);
      for (let i = 0; i < count; i++) {
        positions[i * 3] = (Math.random() - 0.5) * 180;
        positions[i * 3 + 1] = Math.random() * 70;
        positions[i * 3 + 2] = (Math.random() - 0.5) * 180;
      }
      const geom = new THREE.BufferGeometry();
      geom.setAttribute('position', new THREE.BufferAttribute(positions, 3));
      const mat = new THREE.PointsMaterial({
        color: 0xbfe6ff,
        size: 0.7,
        transparent: true,
        opacity: 0.65
      });
      this.rainParticles = new THREE.Points(geom, mat);
      this.weatherGroup.add(this.rainParticles);
    }

    if (this.rainParticles) {
      this.rainParticles.visible = Boolean(enabled);
    }
  }

  _updateSensorBeacon(envData) {
    if (!this.sensorGroup) return;

    // Bersihkan beacon lama
    while (this.sensorGroup.children.length > 0) {
      const child = this.sensorGroup.children[0];
      this.sensorGroup.remove(child);
    }

    const pos = this.gpsTo3D(-7.30066, 112.67123);
    const aqi = Number(envData.air_quality?.us_aqi ?? 50);
    const floodStatus = String(envData.unesa_sensors?.flood_status || 'NORMAL').toUpperCase();
    const tempVal = typeof envData.temperature?.current_c === 'number'
      ? `${Math.round(envData.temperature.current_c * 10) / 10}°C`
      : '--°C';

    let accentHex = 0x4ade80; // Hijau aman
    let accentCss = '#4ADE80';
    if (floodStatus === 'BAHAYA' || floodStatus === 'DARURAT' || aqi > 150) {
      accentHex = 0xf87171;
      accentCss = '#F87171';
    } else if (floodStatus === 'WASPADA' || aqi > 100) {
      accentHex = 0xfbbf24;
      accentCss = '#FBBF24';
    }

    const pillarGeom = new THREE.CylinderGeometry(0.22, 0.35, 5.2, 12);
    const pillarMat = new THREE.MeshStandardMaterial({
      color: 0x1e3b2f,
      metalness: 0.35,
      roughness: 0.45
    });
    const pillar = new THREE.Mesh(pillarGeom, pillarMat);
    pillar.position.set(pos[0], 3.8, pos[2]);
    this.sensorGroup.add(pillar);

    const orbGeom = new THREE.OctahedronGeometry(0.95, 0);
    const orbMat = new THREE.MeshStandardMaterial({
      color: accentHex,
      emissive: accentHex,
      emissiveIntensity: 0.55,
      roughness: 0.25
    });
    const orb = new THREE.Mesh(orbGeom, orbMat);
    orb.position.set(pos[0], 7.2, pos[2]);
    this.sensorGroup.add(orb);

    const ringGeom = new THREE.RingGeometry(1.1, 1.55, 32);
    const ringMat = new THREE.MeshBasicMaterial({
      color: accentHex,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0.7
    });
    const ring = new THREE.Mesh(ringGeom, ringMat);
    ring.rotation.x = -Math.PI / 2;
    ring.position.set(pos[0], 1.35, pos[2]);
    this.sensorGroup.add(ring);

    // Label Sprite di atas Beacon Sensor USSC
    const canvas = document.createElement('canvas');
    canvas.width = 460;
    canvas.height = 104;
    const ctx = canvas.getContext('2d');

    ctx.fillStyle = 'rgba(18, 38, 29, 0.92)';
    ctx.beginPath();
    ctx.roundRect(8, 8, 444, 88, 24);
    ctx.fill();
    ctx.lineWidth = 4;
    ctx.strokeStyle = accentCss;
    ctx.stroke();

    ctx.fillStyle = '#FAF7F0';
    ctx.font = 'bold 26px "Plus Jakarta Sans", sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText(`📡 Sensor USSC • ${tempVal} • ${floodStatus}`, 230, 48);

    ctx.fillStyle = accentCss;
    ctx.font = '700 20px "Plus Jakarta Sans", sans-serif';
    ctx.fillText(`AQI ${aqi} • Klik untuk detail`, 230, 78);

    const texture = new THREE.CanvasTexture(canvas);
    texture.needsUpdate = true;
    const spriteMat = new THREE.SpriteMaterial({ map: texture, transparent: true, depthTest: false });
    const sprite = new THREE.Sprite(spriteMat);
    sprite.scale.set(13, 3.0, 1);
    sprite.position.set(pos[0], 10.6, pos[2]);
    sprite.userData = { isEnvBeacon: true };
    this.sensorGroup.add(sprite);

    this.sensorBeacon = { orb, ring, sprite };
  }
}

// Inisialisasi instance global singleton
window.nesa3DMap = new Nesa3DMapManager();
