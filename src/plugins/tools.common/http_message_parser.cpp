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
*     message parser for browser-generated http request
*
* Revision history:
*     Feb. 2016, Tianyi Wang, first version
*     Jun. 2016, Zuoyan Qin, second version
*     xxxx-xx-xx, author, fix bug about xxx
*/

# include <dsn/utility/ports.h>
# include <dsn/tool-api/rpc_message.h>
# include <dsn/utility/singleton.h>
# include <dsn/cpp/utils.h>
# include <vector>
# include <iomanip>
# include <cstring>
# include <cstdio>
# include <algorithm>
# include <cctype>
# include <utility>
# include <limits>
# include <new>
# include "http_message_parser.h"
# include <dsn/cpp/serialization.h>

# ifdef __TITLE__
# undef __TITLE__
# endif
# define __TITLE__ "http.message.parser"

namespace dsn{

http_message_parser::http_message_parser()
{
    utils::split_args(dsn_config_get_value_string(
        "network", "http_rpc_allowed_origins", "",
        "comma-separated exact browser origins allowed to call HTTP RPC"), _allowed_origins, ',');
    memset(&_parser_setting, 0, sizeof(_parser_setting));
    _parser.data = this;
    _parser_setting.on_message_begin = [](http_parser* parser)->int
    {
        auto owner = static_cast<http_message_parser*>(parser->data);

        owner->_current_message.reset(message_ex::create_receive_message_with_standalone_header(blob()));
        if (!owner->_current_message)
        {
            derror("http message creation failed");
            return 1;
        }

        owner->_url.clear();
        owner->_header_field.clear();
        owner->_header_value.clear();
        owner->_origin.clear();
        owner->_preflight_method.clear();
        owner->_content_type.clear();
        owner->_reading_value = false;
        owner->_headers_complete = false;
        owner->_has_origin = false;
        owner->_has_rpc_name = false;

        message_header* header = owner->_current_message->header;
        header->hdr_length = sizeof(message_header);
        header->hdr_crc32 = header->body_crc32 = CRC_INVALID;
        return 0;
    };
    _parser_setting.on_url = [](http_parser* parser, const char *at, size_t length)->int
    {
        static_cast<http_message_parser*>(parser->data)->_url.append(at, length);
        return 0;
    };
    _parser_setting.on_header_field = [](http_parser* parser, const char *at, size_t length)->int
    {
        auto owner = static_cast<http_message_parser*>(parser->data);
        if (owner->_headers_complete)
        {
            return 0;
        }
        if (owner->_reading_value)
        {
            if (!owner->parse_header())
            {
                return 1;
            }
            owner->_header_field.clear();
            owner->_header_value.clear();
            owner->_reading_value = false;
        }
        owner->_header_field.append(at, length);
        return 0;
    };
    _parser_setting.on_header_value = [](http_parser* parser, const char *at, size_t length)->int
    {
        auto owner = static_cast<http_message_parser*>(parser->data);
        if (owner->_headers_complete)
        {
            return 0;
        }
        owner->_reading_value = true;
        owner->_header_value.append(at, length);
        return 0;
    };
    _parser_setting.on_headers_complete = [](http_parser* parser)->int
    {
        auto owner = static_cast<http_message_parser*>(parser->data);
        if (!owner->parse_header())
        {
            return -1;
        }
        owner->_header_field.clear();
        owner->_header_value.clear();
        owner->_reading_value = false;
        owner->_headers_complete = true;
        message_header* header = owner->_current_message->header;
        // Set the 4-byte magic without a misaligned load: reading *(uint32_t*)"GET " etc.
        // dereferences a 1-byte-aligned string literal as a uint32_t, which is undefined
        // behavior (UBSan flags it; a SIGBUS hazard on strict-alignment ISAs such as arm64).
        // memcpy is byte-for-byte identical and alignment-safe.
        if (parser->type == HTTP_REQUEST)
        {
            if (!owner->allow_request(parser->method))
            {
                dwarn("rejected HTTP RPC method or origin");
                return -1;
            }
            if (parser->method == HTTP_OPTIONS)
            {
                std::memcpy(&header->hdr_type, "OPTI", sizeof(uint32_t));
                owner->_current_message->http_preflight = true;
            }
            else
            {
                if (!owner->parse_url() || (header->rpc_name[0] == '\0') ||
                    (header->context.u.serialize_format < DSF_THRIFT_BINARY) ||
                    (header->context.u.serialize_format > DSF_JSON))
                {
                    derror("HTTP RPC request does not have valid routing metadata");
                    return -1;
                }
                std::memcpy(&header->hdr_type, "POST", sizeof(uint32_t));
            }
            header->context.u.is_request = 1;
            owner->_current_message->http_origin = owner->_origin;
        }
        else if (parser->type == HTTP_RESPONSE)
        {
            memcpy(&header->hdr_type, "HTTP", sizeof(uint32_t));
            header->context.u.is_request = 0;
        }        
        else
        {
            derror("invalid http type %d and method %d", parser->type, parser->method);
            return -1;
        }
        return 0;
    };
    _parser_setting.on_body = [](http_parser* parser, const char *at, size_t length)->int
    {
        auto owner = static_cast<http_message_parser*>(parser->data);
        if (!owner->_current_message)
        {
            derror("http body received without an active message");
            return 1;
        }
        if (owner->_current_message->http_preflight)
        {
            return 0;
        }
        dassert(owner->_current_buffer.buffer() != nullptr, "the read buffer is not owning");

        // http_parser may deliver the body in several segments (chunked encoding, or a body
        // split across multiple socket reads). The previous code moved _current_message into
        // _received_messages on the very first segment, so any subsequent segment dereferenced
        // a moved-from (null) _current_message and crashed. Accumulate here instead and only
        // finalize the message in on_message_complete.
        auto& body_buf = *owner->_current_message->buffers.rbegin();
        unsigned int old_len = body_buf.length();

        // http_parser reports each body segment's size as a size_t, but a blob's length is a
        // 32-bit unsigned int. A body whose accumulated size would exceed that (one huge segment
        // or many smaller ones) previously either truncated via static_cast (mis-sizing the blob
        // on the fast path) or under-allocated the destination and heap-overflowed in memcpy (slow
        // path). Reject it by closing the connection, the same graceful failure the parser already
        // uses for other malformed input.
        if (length > static_cast<size_t>((std::numeric_limits<unsigned int>::max)()) - old_len)
        {
            derror("http message body too large (already %u bytes, +%zu more), closing connection",
                   old_len, static_cast<size_t>(length));
            return 1;
        }

        if (old_len == 0)
        {
            // fast path: first (and usually only) segment references the read buffer directly.
            body_buf.assign(owner->_current_buffer.buffer(),
                            static_cast<int>(at - owner->_current_buffer.buffer_ptr()),
                            static_cast<unsigned int>(length));
        }
        else
        {
            // more than one segment: concatenate into a fresh contiguous buffer so no earlier
            // segment is lost (a single blob slice cannot span non-contiguous segments).
            unsigned int new_len = old_len + static_cast<unsigned int>(length);
            std::shared_ptr<char> holder;
            try
            {
                holder = make_shared_array<char>(new_len);
            }
            catch (const std::bad_alloc&)
            {
                // A hostile or buggy client can declare a body big enough that this allocation
                // fails. make_shared_array uses new[], which throws std::bad_alloc; this callback
                // runs on the network IO thread with no surrounding try/catch, so an escaping
                // exception would abort the whole process. Fail just this connection instead.
                derror("http message body allocation failed (%u bytes), closing connection", new_len);
                return 1;
            }
            memcpy(holder.get(), body_buf.data(), old_len);
            memcpy(holder.get() + old_len, at, length);
            body_buf.assign(std::move(holder), 0, new_len);
        }
        owner->_current_message->header->body_length = owner->_current_message->buffers.rbegin()->length();
        return 0;
    };
    _parser_setting.on_message_complete = [](http_parser* parser)->int
    {
        auto owner = static_cast<http_message_parser*>(parser->data);
        if (!owner->_current_message)
        {
            derror("http message completed without an active message");
            return 1;
        }
        // The message (including any body) is fully parsed now; hand it off. Doing this here
        // rather than in on_body also fixes bodyless requests (e.g. GET), which never trigger
        // on_body and were therefore previously never delivered.
        owner->_received_messages.emplace(std::move(owner->_current_message));
        return 0;
    };
    http_parser_init(&_parser, HTTP_BOTH);
}

bool http_message_parser::parse_url()
{
    std::vector<std::string> parts;
    utils::split_args(_url.c_str(), parts, '/');
    if (parts.size() != 3)
    {
        return _has_rpc_name;
    }

    auto& header = *_current_message->header;
    const auto format = enum_from_string(parts[0].c_str(), DSF_INVALID);
    if ((format == DSF_INVALID) ||
        !::dsn::utils::lexical_cast_integer<int>(parts[1], header.client.thread_hash) ||
        (parts[2].size() >= sizeof(header.rpc_name)))
    {
        return false;
    }
    header.context.u.serialize_format = format;
    std::memcpy(header.rpc_name, parts[2].c_str(), parts[2].size() + 1);
    return true;
}

bool http_message_parser::parse_header()
{
    auto& field = _header_field;
    const auto& value = _header_value;
    std::transform(field.begin(), field.end(), field.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    auto& header = *_current_message->header;
    if (field == "origin")
    {
        if (_has_origin)
        {
            return false;
        }
        _has_origin = true;
        _origin = value;
    }
    else if (field == "access-control-request-method")
    {
        _preflight_method = value;
    }
    else if (field == "content-type")
    {
        _content_type = value.substr(0, value.find(';'));
        std::transform(_content_type.begin(), _content_type.end(), _content_type.begin(),
                       [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    }
    else if (field == "rpc_name")
    {
        if (value.empty() || (value.size() >= sizeof(header.rpc_name)))
        {
            return false;
        }
        _has_rpc_name = true;
        std::memcpy(header.rpc_name, value.c_str(), value.size() + 1);
    }
    else if (field == "server_error")
    {
        if (value.size() >= sizeof(header.server.error_name))
        {
            return false;
        }
        std::memcpy(header.server.error_name, value.c_str(), value.size() + 1);
    }
    else if (field == "serialize_format")
    {
        const auto format = enum_from_string(value.c_str(), DSF_INVALID);
        if (format == DSF_INVALID)
        {
            return false;
        }
        header.context.u.serialize_format = format;
    }
    else if (field == "from_address")
    {
        const auto colon = value.find(':');
        uint32_t host;
        uint16_t port;
        if ((colon == std::string::npos) ||
            !rpc_address::try_parse_ipv4(value.substr(0, colon).c_str(), host) ||
            !::dsn::utils::lexical_cast_integer(value.substr(colon + 1), port))
        {
            return false;
        }
        header.from_address.assign_ipv4(host, port);
    }
    else if (field == "id")
    {
        return ::dsn::utils::lexical_cast_integer(value, header.id);
    }
    else if (field == "trace_id")
    {
        return ::dsn::utils::lexical_cast_integer(value, header.trace_id);
    }
    else if (field == "app_id")
    {
        return ::dsn::utils::lexical_cast_integer(value, header.gpid.u.app_id);
    }
    else if (field == "partition_index")
    {
        return ::dsn::utils::lexical_cast_integer(value, header.gpid.u.partition_index);
    }
    else if (field == "client_timeout")
    {
        return ::dsn::utils::lexical_cast_integer(value, header.client.timeout_ms);
    }
    else if (field == "client_thread_hash")
    {
        return ::dsn::utils::lexical_cast_integer(value, header.client.thread_hash);
    }
    else if (field == "client_partition_hash")
    {
        return ::dsn::utils::lexical_cast_integer(value, header.client.partition_hash);
    }
    return true;
}

bool http_message_parser::allow_request(unsigned int method)
{
    if (_has_origin)
    {
        const bool allowed = ((_origin.compare(0, 7, "http://") == 0) ||
                              (_origin.compare(0, 8, "https://") == 0)) &&
            (std::find(_allowed_origins.begin(), _allowed_origins.end(), _origin) != _allowed_origins.end());
        return allowed && ((method == HTTP_POST) ||
                           ((method == HTTP_OPTIONS) && (_preflight_method == "POST")));
    }

    // Forms and other simple browser requests cannot set these native RPC headers.
    return (method == HTTP_POST) && (_has_rpc_name || (_content_type == "application/json") ||
                                   (_content_type == "application/vnd.apache.thrift.json"));
}

void http_message_parser::reset()
{
    // Datagram transports reuse this parser for the next peer.
    _current_message.reset();
    while (!_received_messages.empty())
    {
        _received_messages.pop();
    }
    http_parser_init(&_parser, HTTP_BOTH);
}

message_ex* http_message_parser::get_message_on_receive(message_reader* reader, /*out*/ int& read_next)
{
    read_next = 4096;

    if (reader->_buffer_occupied > 0)
    {
        _current_buffer = reader->_buffer;
        auto occupied = reader->_buffer_occupied;
        auto nparsed = http_parser_execute(&_parser, &_parser_setting, reader->_buffer.data(), occupied);
        _current_buffer = blob();
        reader->_buffer = reader->_buffer.range(nparsed);
        reader->_buffer_occupied -= nparsed;
        if ((nparsed != occupied) || (HTTP_PARSER_ERRNO(&_parser) != HPE_OK))
        {
            derror("http message parse failed");
            read_next = -1;
            return nullptr;
        }

        if (_parser.upgrade)
        {
            derror("unsupported http protocol");
            read_next = -1;
            return nullptr;
        }
    }

    if (!_received_messages.empty())
    {
        auto msg = std::move(_received_messages.front());
        _received_messages.pop();

        dinfo("rpc_name = %s, from_address = %s, seq_id = %" PRIu64 ", trace_id = %016" PRIx64,
            msg->header->rpc_name, msg->header->from_address.to_string(),
            msg->header->id, msg->header->trace_id);

        msg->hdr_format = NET_HDR_HTTP;
        return msg.release();
    }
    else
    {
        return nullptr;
    }
}

void http_message_parser::prepare_on_send(message_ex *msg)
{
    auto& header = msg->header;
    auto& buffers = msg->buffers;

    // construct http header blob
    std::string header_str;
    if (header->context.u.is_request)
    {
        std::stringstream ss;
        ss << "POST /" << header->rpc_name << " HTTP/1.1\r\n";
        ss << "Content-Type: text/plain\r\n";
        ss << "id: " << header->id << "\r\n";
        ss << "trace_id: " << header->trace_id << "\r\n";
        ss << "rpc_name: " << header->rpc_name << "\r\n";
        ss << "app_id: " << header->gpid.u.app_id << "\r\n";
        ss << "partition_index: " << header->gpid.u.partition_index << "\r\n";
        ss << "serialize_format: " << enum_to_string((dsn_msg_serialize_format)header->context.u.serialize_format) << "\r\n";
        ss << "from_address: " << header->from_address.to_string() << "\r\n";
        ss << "client_timeout: " << header->client.timeout_ms << "\r\n";
        ss << "client_thread_hash: " << header->client.thread_hash << "\r\n";
        ss << "client_partition_hash: " << header->client.partition_hash << "\r\n";
        ss << "Content-Length: " << msg->body_size() << "\r\n";
        ss << "\r\n";
        header_str = ss.str();
    }
    else
    {
        std::stringstream ss;
        ss << (msg->http_preflight ? "HTTP/1.1 204 No Content\r\n" : "HTTP/1.1 200 OK\r\n");
        ss << "Vary: Origin\r\n";
        if (!msg->http_origin.empty())
        {
            ss << "Access-Control-Allow-Origin: " << msg->http_origin << "\r\n";
            if (msg->http_preflight)
            {
                ss << "Access-Control-Allow-Headers: Content-Type\r\n";
                ss << "Access-Control-Allow-Methods: POST\r\n";
            }
            else
            {
                ss << "Access-Control-Expose-Headers: server_error\r\n";
            }
        }
        if (!msg->http_preflight)
        {
            ss << "Content-Type: text/plain\r\n";
            ss << "id: " << header->id << "\r\n";
            ss << "trace_id: " << header->trace_id << "\r\n";
            ss << "rpc_name: " << header->rpc_name << "\r\n";
            ss << "serialize_format: " << enum_to_string((dsn_msg_serialize_format)header->context.u.serialize_format) << "\r\n";
            ss << "from_address: " << header->from_address.to_string() << "\r\n";
            ss << "server_error: " << header->server.error_name << "\r\n";
            ss << "Content-Length: " << msg->body_size() << "\r\n";
        }
        ss << "\r\n";
        header_str = ss.str();
    }
    unsigned int header_len = header_str.size();
    std::shared_ptr<char> header_holder(static_cast<char*>(dsn_transient_malloc(header_len)), [](char* c) {dsn_transient_free(c);});
    memcpy(header_holder.get(), header_str.data(), header_len);

    unsigned int dsn_size = sizeof(message_header) + header->body_length;
    int dsn_buf_count = 0;
    while (dsn_size > 0 && dsn_buf_count < buffers.size())
    {
        blob& buf = buffers[dsn_buf_count];
        dassert(dsn_size >= buf.length(), "");
        dsn_size -= buf.length();
        ++dsn_buf_count;
    }
    dassert(dsn_size == 0, "");

    // put header_bb at the end
    buffers.resize(dsn_buf_count);
    buffers.emplace_back(blob(std::move(header_holder), header_len));
}

int http_message_parser::get_buffer_count_on_send(message_ex* msg)
{
    return (int)msg->buffers.size();
}

int http_message_parser::get_buffers_on_send(message_ex* msg, send_buf* buffers)
{
    auto& msg_header = msg->header;
    auto& msg_buffers = msg->buffers;

    // leave buffers[0] to header
    int i = 1;
    // we must skip the dsn message header
    unsigned int offset = sizeof(message_header);
    unsigned int dsn_size = sizeof(message_header) + msg_header->body_length;
    int dsn_buf_count = 0;
    while (dsn_size > 0 && dsn_buf_count < msg_buffers.size())
    {
        blob& buf = msg_buffers[dsn_buf_count];
        dassert(dsn_size >= buf.length(), "");
        dsn_size -= buf.length();
        ++dsn_buf_count;

        if (offset >= buf.length())
        {
            offset -= buf.length();
            continue;
        }
        buffers[i].buf = (void*)(buf.data() + offset);
        buffers[i].sz = buf.length() - offset;
        offset = 0;
        ++i;
    }
    dassert(dsn_size == 0, "");
    dassert(dsn_buf_count + 1 == msg_buffers.size(), "must have 1 more blob at the end");

    // set header
    blob& header_bb = msg_buffers[dsn_buf_count];
    buffers[0].buf = (void*)header_bb.data();
    buffers[0].sz = header_bb.length();

    return i;
}

}
