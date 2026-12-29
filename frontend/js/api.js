/* ==========================================================================
   GT Automate AI — API client
   Thin fetch wrapper around the Flask JSON API.

   Success envelope from the backend: { ok: true, data: ... }
   Error envelope:                      { ok: false, error: { code, message, field?, details? } }

   Every method returns the unwrapped `data` or throws an ApiError carrying
   code / message / field / details / status so the UI can show the REAL
   backend error instead of inventing one.
   ========================================================================== */
(function () {
  "use strict";

  class ApiError extends Error {
    constructor(message, options) {
      super(message);
      const opts = options || {};
      this.name = "ApiError";
      this.code = opts.code || "request_failed";
      this.status = opts.status || 0;
      this.field = opts.field || null;
      this.details = opts.details || null;
    }
  }

  function buildUrl(path, query) {
    if (!query) return path;
    var parts = [];
    Object.keys(query).forEach(function (key) {
      var value = query[key];
      if (value === undefined || value === null || value === "") return;
      parts.push(encodeURIComponent(key) + "=" + encodeURIComponent(String(value)));
    });
    if (!parts.length) return path;
    return path + (path.indexOf("?") === -1 ? "?" : "&") + parts.join("&");
  }

  async function readPayload(response) {
    var text = "";
    try {
      text = await response.text();
    } catch (err) {
      return null;
    }
    if (!text) return null;
    try {
      return JSON.parse(text);
    } catch (err) {
      return null;
    }
  }

  function fallbackMessage(status) {
    if (status === 413) return "The request is too large. The maximum upload size is 10 MB.";
    if (status === 404) return "The requested resource was not found.";
    if (status === 405) return "That action is not allowed on this endpoint.";
    if (status >= 500) return "The server hit an unexpected error. Check the terminal logs for details.";
    return "The request failed (HTTP " + status + ").";
  }

  /**
   * Perform an API request.
   * @param {string} method  HTTP method
   * @param {string} path    e.g. "/api/leads"
   * @param {{body?: any, formData?: FormData, query?: object, signal?: AbortSignal}} [options]
   */
  async function request(method, path, options) {
    var opts = options || {};
    var url = buildUrl(path, opts.query);
    var fetchOptions = { method: method, headers: { Accept: "application/json" } };

    if (opts.signal) fetchOptions.signal = opts.signal;
    if (opts.formData) {
      // Let the browser set the multipart boundary header itself.
      fetchOptions.body = opts.formData;
    } else if (opts.body !== undefined) {
      fetchOptions.headers["Content-Type"] = "application/json";
      fetchOptions.body = JSON.stringify(opts.body);
    }

    var response;
    try {
      response = await fetch(url, fetchOptions);
    } catch (err) {
      if (err && err.name === "AbortError") throw err;
      throw new ApiError(
        "Could not reach the GT Automate AI server. Make sure it is running (python run.py), then try again.",
        { code: "network_error", status: 0 }
      );
    }

    var payload = await readPayload(response);
    if (response.ok && payload && payload.ok === true) {
      return payload.data;
    }

    if (payload && payload.ok === false && payload.error) {
      var e = payload.error;
      throw new ApiError(e.message || fallbackMessage(response.status), {
        code: e.code || "http_" + response.status,
        status: response.status,
        field: e.field || null,
        details: e.details || null,
      });
    }

    throw new ApiError(fallbackMessage(response.status), {
      code: "http_" + response.status,
      status: response.status,
    });
  }

  var api = {
    ApiError: ApiError,
    request: request,
    get: function (path, query, options) {
      return request("GET", path, Object.assign({}, options, { query: query }));
    },
    post: function (path, body, options) {
      return request("POST", path, Object.assign({}, options, { body: body === undefined ? {} : body }));
    },
    put: function (path, body, options) {
      return request("PUT", path, Object.assign({}, options, { body: body }));
    },
    patch: function (path, body, options) {
      return request("PATCH", path, Object.assign({}, options, { body: body }));
    },
    del: function (path, options) {
      return request("DELETE", path, options);
    },
    upload: function (path, formData, options) {
      return request("POST", path, Object.assign({}, options, { formData: formData }));
    },
  };

  window.GT = window.GT || {};
  window.GT.api = api;
  window.GT.ApiError = ApiError;
})();
