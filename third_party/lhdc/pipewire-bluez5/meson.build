# PipeWire's Bluetooth plugin (spa/plugins/bluez5), built on its own: PipeWire 1.6.2, the version Ubuntu 26.04 ships,
# with the four upstream commits that add LHDC V5 (COMMITS.txt). Everything else is PipeWire's own (MIT, COPYING).
# It replaces Ubuntu's libspa-0.2-bluetooth files (build.sh: build_bluez5_lhdc), configured as Ubuntu's are: the native
# HSP/HFP backend with ModemManager, oFono and hsphfpd; SBC, LDAC (with ABR), aptX/aptX HD, FastStream, Opus, LC3,
# mSBC, CVSD, G.722; plus LHDC V5 through liblhdcv5 (third_party/liblhdcv5).
project('huginn-pipewire-bluez5', 'c', version : '1.6.2', meson_version : '>= 0.61.1', default_options : ['c_std=gnu11', 'buildtype=release'])

cc = meson.get_compiler('c')
gnome = import('gnome')

cc_flags = [
  '-fvisibility=hidden', '-fno-strict-aliasing', '-fno-strict-overflow', '-DSPA_AUDIO_MAX_CHANNELS=128u',
  '-Werror=format', '-Wno-error=format-overflow', '-Wno-missing-field-initializers', '-Wno-unused-parameter',
  '-Wno-pedantic', '-Werror=return-type', '-D_GNU_SOURCE', '-DFASTPATH',
]
add_project_arguments(cc.get_supported_arguments(cc_flags), language : 'c')

libdir = get_option('prefix') / get_option('libdir')
spa_plugindir = libdir / 'spa-0.2'
spa_datadir = get_option('prefix') / get_option('datadir') / 'spa-0.2'

mathlib = cc.find_library('m', required : false)
dbus_dep = dependency('dbus-1')
bluez_dep = dependency('bluez', version : '>= 4.101')
bluez_glib2_dep = dependency('glib-2.0')
bluez_gio_dep = dependency('gio-2.0')
bluez_gio_unix_dep = dependency('gio-unix-2.0')
sbc_dep = dependency('sbc')
ldac_dep = dependency('ldacBT-enc', required : false)
ldac_abr_dep = dependency('ldacBT-abr', required : false)
aptx_dep = dependency('libfreeaptx', required : false)
opus_dep = dependency('opus', required : false)
lc3_dep = dependency('lc3', required : false)
lhdc_dep = dependency('lhdcv5', required : get_option('lhdc'))
libusb_dep = dependency('libusb-1.0', required : false)
mm_dep = dependency('ModemManager', version : '>= 1.10.0', required : get_option('bluez5-backend-native-mm'))
# codecs Ubuntu builds without (AAC needs fdk-aac; LC3plus, SSC and spandsp aren't in Ubuntu)
fdk_aac_dep = dependency('', required : false)
lc3plus_dep = dependency('', required : false)
ssc_dep = dependency('', required : false)
spandsp_dep = dependency('', required : false)
ldac_dec_dep = dependency('', required : false)
bluez5_deps = [ mathlib, dbus_dep, sbc_dep, bluez_dep, bluez_glib2_dep, bluez_gio_dep, bluez_gio_unix_dep ]

cdata = configuration_data()
cdata.set('HAVE_BLUEZ_5_BACKEND_NATIVE', true)
cdata.set('HAVE_BLUEZ_5_BACKEND_HSP_NATIVE', true)
cdata.set('HAVE_BLUEZ_5_BACKEND_HFP_NATIVE', true)
cdata.set('HAVE_BLUEZ_5_BACKEND_NATIVE_MM', mm_dep.found())
cdata.set('HAVE_BLUEZ_5_BACKEND_OFONO', true)
cdata.set('HAVE_BLUEZ_5_BACKEND_HSPHFPD', true)
cdata.set('HAVE_BLUEZ_5_HCI', dependency('bluez', version : '< 6', required : false).found())
cdata.set('HAVE_LIBUSB', libusb_dep.found())
cdata.set('HAVE_SPANDSP', false)
cdata.set('HAVE_REALLOCARRAY', cc.has_function('reallocarray', prefix : '#include <stdlib.h>', args : ['-D_GNU_SOURCE']))
cdata.set_quoted('SPADATADIR', spa_datadir)
cdata.set_quoted('PLUGINDIR', spa_plugindir)
cdata.set_quoted('PACKAGE_VERSION', meson.project_version())
configinc = include_directories('.')

spa_dep = declare_dependency(include_directories : [include_directories('spa/include'), include_directories('spa/include-private')])

subdir('spa/plugins/bluez5')

# (after the plugin's own cdata.set calls: meson won't take more values once config.h is written)
configure_file(output : 'config.h', configuration : cdata)
