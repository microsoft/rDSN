/*
 * The MIT License (MIT)
 *
 * Copyright (c) 2015 Microsoft Corporation
 * 
 * -=- Robust Distributed System Nucleus (rDSN) -=- 
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy
 * of this software and associated documentation files (the "Software"), to deal
 * in the Software without restriction, including without limitation the rights
 * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the Software is
 * furnished to do so, subject to the following conditions:
 *
 * The above copyright notice and this permission notice shall be included in
 * all copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
 * THE SOFTWARE.
 */

/*
 * Description:
 *     What is this file about?
 *
 * Revision history:
 *     xxxx-xx-xx, author, first version
 *     xxxx-xx-xx, author, fix bug about xxx
 */
# include "nfs_server_impl.h"
# include <algorithm>
# include <cctype>
# include <utility>
# include <cinttypes>
# include <limits>
# include <vector>
# include <sys/stat.h>
# if defined(_WIN32)
# include <windows.h>
# else
# include <cerrno>
# include <dirent.h>
# include <memory>
# endif

namespace dsn {
    namespace service {

        namespace {
            using ::dsn::utils::filesystem::path_combine;

            std::string slash_path(std::string path)
            {
# if defined(_WIN32)
                std::replace(path.begin(), path.end(), '\\', '/');
# endif
                return path;
            }

            bool canonical_path(const std::string& path, std::string& result)
            {
# if defined(_WIN32)
                auto handle = ::CreateFileA(path.c_str(), 0,
                    FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr,
                    OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, nullptr);
                if (handle == INVALID_HANDLE_VALUE)
                {
                    return false;
                }
                char resolved[MAX_PATH + 4];
                const auto size = ::GetFinalPathNameByHandleA(handle, resolved, sizeof(resolved), 0);
                ::CloseHandle(handle);
                if ((size <= 4) || (size >= sizeof(resolved)))
                {
                    return false;
                }
                result.assign(resolved + 4, size - 4);
# else
                if (!::dsn::utils::filesystem::get_absolute_path(path, result))
                {
                    return false;
                }
# endif
                result = slash_path(std::move(result));
                return true;
            }

            bool path_is_within(const std::string& root, const std::string& path)
            {
                if (path.size() < root.size() ||
                    (path.size() != root.size() && root.back() != '/' && path[root.size()] != '/'))
                {
                    return false;
                }
                return path.compare(0, root.size(), root) == 0;
            }

            bool is_absolute(const std::string& path)
            {
# if defined(_WIN32)
                return (path.size() >= 3) && std::isalpha(static_cast<unsigned char>(path[0])) &&
                       (path[1] == ':') && (path[2] == '/');
# else
                return !path.empty() && (path.front() == '/');
# endif
            }

            bool valid_path(const std::string& path, bool absolute)
            {
                if (path.empty() || (path.find('\0') != std::string::npos) ||
                    (path.find('\\') != std::string::npos) || nfs_path_has_parent_ref(path) ||
                    (!absolute && (path.front() == '/')))
                {
                    return false;
                }
# if defined(_WIN32)
                if (path.find(':', absolute ? 2 : 0) != std::string::npos)
                {
                    return false;
                }
                for (size_t begin = absolute ? 3 : 0; begin < path.size();)
                {
                    const auto end = path.find('/', begin);
                    const auto part = path.substr(begin, end == std::string::npos ? end : end - begin);
                    if (!part.empty() && part != "." && ((part.back() == '.') || (part.back() == ' ')))
                    {
                        return false;
                    }
                    if (end == std::string::npos)
                    {
                        break;
                    }
                    begin = end + 1;
                }
# endif
                return true;
            }

            error_code resolve_source(const std::string& root,
                                      const std::string& source,
                                      std::string& folder)
            {
                if (root.empty())
                {
                    return ERR_SERVICE_NOT_FOUND;
                }
                auto path = slash_path(source);
                const bool absolute = is_absolute(path);
                if (!valid_path(path, absolute) || (absolute && !path_is_within(root, path)))
                {
                    return ERR_INVALID_PARAMETERS;
                }
                if (!canonical_path(absolute ? path : path_combine(root, path), folder))
                {
                    return ERR_OBJECT_NOT_FOUND;
                }
                if (!path_is_within(root, folder))
                {
                    return ERR_INVALID_PARAMETERS;
                }
                return ::dsn::utils::filesystem::directory_exists(folder) ? ERR_OK : ERR_OBJECT_NOT_FOUND;
            }

            bool regular_file_size(const std::string& path, uint64_t& size)
            {
# if defined(_WIN32)
                struct _stat64 info;
                if ((::_stat64(path.c_str(), &info) != 0) || ((info.st_mode & _S_IFMT) != _S_IFREG))
# else
                struct stat info;
                if ((::stat(path.c_str(), &info) != 0) || !S_ISREG(info.st_mode))
# endif
                {
                    return false;
                }
                size = static_cast<uint64_t>(info.st_size);
                return true;
            }

            error_code resolve_file(const std::string& folder,
                                    const std::string& name,
                                    std::string& path,
                                    uint64_t& size)
            {
                const auto relative = slash_path(name);
                if (is_absolute(relative) || !valid_path(relative, false))
                {
                    return ERR_INVALID_PARAMETERS;
                }
                if (!canonical_path(path_combine(folder, relative), path))
                {
                    return ERR_OBJECT_NOT_FOUND;
                }
                if (!path_is_within(folder, path))
                {
                    return ERR_INVALID_PARAMETERS;
                }
                return regular_file_size(path, size) ? ERR_OK : ERR_OBJECT_NOT_FOUND;
            }

            bool list_directory_entries(const std::string& dir, std::vector<std::string>& entries)
            {
# if defined(_WIN32)
                return ::dsn::utils::filesystem::get_subpaths(dir, entries, false);
# else
                // The logical nftw walk in get_subpaths can visit a directory via a link
                // first, suppressing the real directory even after we filter out the link.
                std::unique_ptr<DIR, int (*)(DIR*)> stream(::opendir(dir.c_str()), ::closedir);
                if (!stream)
                {
                    return false;
                }
                const auto prefix = dir.back() == '/' ? dir : dir + '/';
                while (true)
                {
                    errno = 0;
                    const auto* child = ::readdir(stream.get());
                    if (child == nullptr)
                    {
                        return errno == 0;
                    }
                    const std::string name(child->d_name);
                    if ((name == ".") || (name == ".."))
                    {
                        continue;
                    }
                    auto path = prefix + name;
                    struct stat info;
                    if (::lstat(path.c_str(), &info) != 0)
                    {
                        return false;
                    }
                    if (!S_ISLNK(info.st_mode))
                    {
                        entries.push_back(std::move(path));
                    }
                }
# endif
            }

            error_code list_files(const std::string& folder, get_file_size_response& response)
            {
                const auto prefix_size = folder.size() + (folder.back() != '/');
                std::vector<std::string> directories{folder};
                while (!directories.empty())
                {
                    auto dir = std::move(directories.back());
                    directories.pop_back();
                    std::vector<std::string> entries;
                    if (!list_directory_entries(dir, entries))
                    {
                        return ERR_FILE_OPERATION_FAILED;
                    }
                    for (auto& entry : entries)
                    {
                        entry = slash_path(std::move(entry));
                        std::string canonical;
                        // Do not recurse through links or junctions while enumerating an export.
                        if (!canonical_path(entry, canonical) || (canonical != entry))
                        {
                            continue;
                        }
                        if (::dsn::utils::filesystem::directory_exists(entry))
                        {
                            directories.push_back(std::move(entry));
                        }
                        else
                        {
                            uint64_t size;
                            if (regular_file_size(entry, size))
                            {
                                response.file_list.push_back(entry.substr(prefix_size));
                                response.size_list.push_back(size);
                            }
                        }
                    }
                }
                return ERR_OK;
            }
        }

        nfs_service_impl::nfs_service_impl(nfs_opts& opts)
            : ::dsn::serverlet<nfs_service_impl>("nfs"), _opts(opts)
        {
            const std::string configured_root = dsn_config_get_value_string(
                "nfs", "export_root", "", "directory exported for remote NFS reads; empty disables exports");
            if (!configured_root.empty() &&
                (!canonical_path(configured_root, _export_root) ||
                 !is_absolute(_export_root) ||
                 !::dsn::utils::filesystem::directory_exists(_export_root)))
            {
                derror("nfs: invalid export_root '%s'; exports are disabled", configured_root.c_str());
                _export_root.clear();
            }
            _file_close_timer = ::dsn::tasking::enqueue_timer(
                LPC_NFS_FILE_CLOSE_TIMER, this, [this] { close_file(); },
                std::chrono::milliseconds(opts.file_close_timer_interval_ms_on_server));
        }

        void nfs_service_impl::on_copy(const ::dsn::service::copy_request& request, ::dsn::rpc_replier< ::dsn::service::copy_response>& reply)
        {
            //dinfo(">>> on call RPC_COPY end, exec RPC_NFS_COPY");

            // request.size is supplied by the (untrusted) client but the read below targets a
            // buffer of exactly nfs_copy_block_bytes. Reject negative or oversized lengths to
            // avoid a heap buffer overflow when reading the file content into the fixed-size
            // block buffer. A zero length is legal and must be preserved: an empty source file
            // produces a single zero-byte copy request, which has to succeed so the destination
            // empty file still gets created (otherwise one empty file fails the whole transfer).
            if ((request.size < 0) || (static_cast<uint32_t>(request.size) > _opts.nfs_copy_block_bytes) ||
                (request.offset < 0) ||
                (request.offset > (std::numeric_limits<int64_t>::max)() - request.size))
            {
                derror("nfs: invalid copy request size %d (allowed range is [0, %u]) for file %s",
                    request.size, _opts.nfs_copy_block_bytes, request.file_name.c_str());
                ::dsn::service::copy_response resp;
                resp.error = ERR_INVALID_PARAMETERS;
                reply(resp);
                return;
            }

            std::string folder;
            std::string file_path;
            uint64_t file_size = 0;
            auto path_error = resolve_source(_export_root, request.source_dir, folder);
            if (path_error == ERR_OK)
            {
                path_error = resolve_file(folder, request.file_name, file_path, file_size);
            }
            if (path_error != ERR_OK)
            {
                dwarn("nfs: copy rejected by export policy: %s", path_error.to_string());
                copy_response resp;
                resp.error = path_error;
                reply(resp);
                return;
            }
            if ((request.size > 0) && (static_cast<uint64_t>(request.offset + request.size) > file_size))
            {
                copy_response resp;
                resp.error = ERR_FILE_OPERATION_FAILED;
                reply(resp);
                return;
            }

            // An empty source file produces exactly one zero-byte copy request. A
            // zero-length file::read completes with ERR_HANDLE_EOF (not ERR_OK), which the
            // client treats as a copy failure, so the destination empty file would never
            // be created and one empty file would fail the whole transfer. There is no
            // content to ship, so reply success directly without opening or reading the
            // file; the client creates the empty destination on its own O_CREAT open.
            if (request.size == 0)
            {
                ::dsn::service::copy_response resp;
                resp.error = ERR_OK;
                resp.offset = request.offset;
                resp.size = 0;
                reply(resp);
                return;
            }

            dsn_handle_t hfile;

            {
                zauto_lock l(_handles_map_lock);
                auto it = _handles_map.find(file_path); // find file handle cache first

                if (it == _handles_map.end()) // not found
                {
                    int flags = O_RDONLY | O_BINARY;
# if defined(O_NOFOLLOW)
                    flags |= O_NOFOLLOW;
# endif
                    hfile = dsn_file_open(file_path.c_str(), flags, 0);
                    if (hfile)
                    {
                    
                        file_handle_info_on_server* fh = new file_handle_info_on_server;
                        fh->file_handle = hfile;
                        fh->file_access_count = 1;
                        fh->last_access_time = dsn_now_ms();
                        _handles_map.insert(std::pair<std::string, file_handle_info_on_server*>(file_path, fh));
                    }
                }
                else // found
                {
                    hfile = it->second->file_handle;
                    it->second->file_access_count++;
                    it->second->last_access_time = dsn_now_ms();
                }
            }

            dinfo("nfs: copy file %s [%" PRId64 ", %" PRId64 ")",
                file_path.c_str(),
                request.offset,
                request.offset + request.size
                );

            if (hfile == 0)
            {
                derror("file open failed");
                ::dsn::service::copy_response resp;
                resp.error = ERR_OBJECT_NOT_FOUND;
                reply(resp);
                return;
            }

            callback_para cp(reply);
            cp.bb = blob(dsn::make_shared_array<char>(_opts.nfs_copy_block_bytes), _opts.nfs_copy_block_bytes);
            cp.dst_dir = std::move(request.dst_dir);
            cp.file_path = std::move(file_path);
            cp.hfile = hfile;
            cp.offset = request.offset;
            cp.size = request.size;

            auto buffer_save = cp.bb.buffer().get();
            file::read(
                hfile,
                buffer_save,
                request.size,
                request.offset,
                LPC_NFS_READ,
                this,
                [this, cp_cap = std::move(cp)] (error_code err, int sz)
                {
                    internal_read_callback(err, sz, std::move(cp_cap));
                }
                );
        }

        void nfs_service_impl::internal_read_callback(error_code err, size_t sz, callback_para cp)
        {
            {
                zauto_lock l(_handles_map_lock);
                auto it = _handles_map.find(cp.file_path);

                if (it != _handles_map.end())
                {
                    it->second->file_access_count--;
                }
            }

            // A short read (ERR_OK but fewer bytes than requested) means the source file
            // no longer holds the full requested range -- it was truncated, raced with a
            // writer, or is corrupt. cp.bb is allocated with make_shared_array<char>, i.e.
            // uninitialized heap, and is sent in full with resp.size = cp.size (the
            // requested size). Reporting success here would make the client write cp.size
            // bytes whose tail [sz, cp.size) was never filled by the read, corrupting the
            // destination file and disclosing uninitialized heap memory into the replicated
            // data. Fail this copy block through the existing response error channel instead.
            if (err == ERR_OK && sz != cp.size)
            {
                derror("nfs: short read on file %s at offset %" PRId64 ": read %u of %u bytes",
                    cp.file_path.c_str(), cp.offset, (uint32_t)sz, (uint32_t)cp.size);
                err = ERR_FILE_OPERATION_FAILED;
            }

            ::dsn::service::copy_response resp;
            resp.error = err;
            // cp.bb is a full nfs_copy_block_bytes block allocated with make_shared_array<char>,
            // i.e. default-initialized (uninitialized) heap. Only the first cp.size bytes are
            // filled by file::read, so shipping the whole buffer would disclose the uninitialized
            // tail [cp.size, nfs_copy_block_bytes) to the (untrusted) client -- every file's last
            // (partial) block, and any deliberately small copy request, would leak server heap
            // memory into the reply. After the short-read check above, sz == cp.size on the ERR_OK
            // path, so the first cp.size bytes are fully initialized; send exactly those. On an
            // error the client ignores the content, so leave it empty rather than transmitting the
            // uninitialized buffer.
            if (err == ERR_OK)
            {
                resp.file_content = cp.bb.range(0, cp.size);
            }
            resp.offset = cp.offset;
            resp.size = cp.size;

            cp.replier(resp);
        }

        // RPC_NFS_NEW_NFS_GET_FILE_SIZE 
        void nfs_service_impl::on_get_file_size(const ::dsn::service::get_file_size_request& request, ::dsn::rpc_replier< ::dsn::service::get_file_size_response>& reply)
        {
            get_file_size_response resp;
            std::string folder;
            auto err = resolve_source(_export_root, request.source_dir, folder);
            if ((err == ERR_OK) && request.file_list.empty())
            {
                err = list_files(folder, resp);
            }
            else if (err == ERR_OK)
            {
                for (const auto& name : request.file_list)
                {
                    std::string path;
                    uint64_t size;
                    err = resolve_file(folder, name, path, size);
                    if (err != ERR_OK)
                    {
                        break;
                    }
                    resp.size_list.push_back(size);
                    resp.file_list.push_back(slash_path(name));
                }
            }
            if (err != ERR_OK)
            {
                dwarn("nfs: file listing failed: %s", err.to_string());
                resp.file_list.clear();
                resp.size_list.clear();
            }

            resp.error = err.get();
            reply(resp);
        }

        void nfs_service_impl::close_file() // release out-of-date file handle
        {
            zauto_lock l(_handles_map_lock);

            for (auto it = _handles_map.begin(); it != _handles_map.end();)
            {
                auto fptr = it->second;

                // not used and expired
                if (fptr->file_access_count == 0 
                    && dsn_now_ms() - fptr->last_access_time > (uint64_t)_opts.file_close_expire_time_ms)
                {
                    std::string file_name = it->first;
                    dinfo("nfs: close file handle %s", file_name.c_str());
                    it = _handles_map.erase(it);

                    ::dsn::error_code err = dsn_file_close(fptr->file_handle);
                    if (err != ERR_OK)
                    {
                        dwarn("nfs: close file handle %s failed, err = %s",
                              file_name.c_str(),
                              err.to_string());
                    }

                    delete fptr;
                }
                else
                    it++;
            }
        }
    }
}
