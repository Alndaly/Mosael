"use strict";

// scripts/dev-services.sh 启动的本机官网。只认裸站点，不能把填错的私有 Cloud 悄悄改成官方服务。
const DEV_WEBSITE = /^http:\/\/(?:127\.0\.0\.1|localhost|\[::1\]):3100\/*$/i;

/** 只过滤启动器继承的环境。后端仍负责读取 .env、选择默认地址和校验部署配置。 */
function inheritedBackendEnv(parent, warn) {
  const env = { ...parent };
  // Windows 和后端的设置读取都不区分环境变量名大小写。
  for (const key of Object.keys(env)) {
    if (key.toUpperCase() === "MOSAEL_CLOUD_URL" && DEV_WEBSITE.test(env[key]?.trim())) {
      delete env[key];
      warn("Ignoring MOSAEL_CLOUD_URL because it points to the local development website. Using the backend's Cloud configuration.");
    }
  }
  return env;
}

module.exports = { inheritedBackendEnv };
